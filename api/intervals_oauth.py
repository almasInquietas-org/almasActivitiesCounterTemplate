"""
api/intervals_oauth.py - Configurable OAuth Client & Confirmation Page for Intervals.icu
"""
import base64
import hashlib
import hmac
import html
import json
import logging
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from api import api_config as config

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

CLUB_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_NAME_TOKEN_DOMAIN = b"oauth-name-token-v1"
_STATE_TOKEN_DOMAIN = b"oauth-state-token-v1"


class OAuthError(Exception):
    """Exception raised when an OAuth exchange or validation fails."""
    pass


def validate_club_id(club_id: str) -> str:
    """Validate and normalize a club identifier against format and optional allowlist."""
    cleaned = str(club_id or "").strip()
    if not CLUB_ID_PATTERN.fullmatch(cleaned):
        raise ValueError("Invalid club identifier")
    allowed_clubs = getattr(config, "ALLOWED_CLUBS", None) or []
    if allowed_clubs and cleaned not in allowed_clubs:
        raise ValueError("Club identifier is not allowed")
    return cleaned


def exchange_code_for_token(code: str) -> dict[str, str]:
    """
    Exchange an authorization code for an athlete access token.

    Calls POST {config.INTERVALS_OAUTH_BASE_URL}/api/oauth/token with:
      - client_id
      - client_secret
      - code

    Returns:
        dict: {"access_token": str, "athlete_id": str, "intervals_username": str}

    Raises:
        OAuthError: If the HTTP request fails, returns non-200, or has missing fields.
    """
    base_url = (config.INTERVALS_OAUTH_BASE_URL or config.DEFAULT_INTERVALS_OAUTH_BASE_URL).rstrip("/")
    token_url = f"{base_url}/api/oauth/token"

    payload_data = urllib.parse.urlencode({
        "client_id": config.INTERVALS_CLIENT_ID or "",
        "client_secret": config.INTERVALS_CLIENT_SECRET or "",
        "code": code,
    }).encode("utf-8")

    req_headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
        "User-Agent": "AlmasActivitiesCounter/1.0",
    }

    logger.info(
        "[OAuth Request] POST %s | client_id=%s | code=[REDACTED] | code_length=%d | headers=%s",
        token_url,
        config.INTERVALS_CLIENT_ID or "<empty>",
        len(code),
        json.dumps(req_headers),
    )

    req = urllib.request.Request(
        url=token_url,
        data=payload_data,
        headers=req_headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            status_code = getattr(response, "status", 200)
            body = response.read().decode("utf-8")
            logger.info(
                "[OAuth Response] HTTP %s from %s | body_length=%d",
                status_code,
                token_url,
                len(body),
            )
    except urllib.error.HTTPError as err:
        err_body = ""
        try:
            err_body = err.read().decode("utf-8")
        except Exception:
            pass
        if "access_token" in err_body:
            err_body = "[REDACTED]"
        msg = f"OAuth token request failed with HTTP status {err.code}: {err.reason}. Response: {err_body}"
        logger.error("[OAuth Error] %s", msg)
        raise OAuthError(msg) from err
    except urllib.error.URLError as err:
        msg = f"OAuth network error reaching {token_url}: {err.reason}"
        logger.error("[OAuth Error] %s", msg)
        raise OAuthError(msg) from err
    except Exception as err:
        logger.exception("[OAuth Error] Unexpected error during OAuth token exchange: %s", err)
        raise OAuthError("Unexpected error during OAuth token exchange.") from err

    try:
        data: dict[str, Any] = json.loads(body)
    except json.JSONDecodeError as err:
        logger.error("[OAuth Error] Invalid JSON received from OAuth token endpoint (body_length=%d)", len(body))
        raise OAuthError("Invalid JSON received from OAuth token endpoint") from err

    if not isinstance(data, dict):
        msg = f"Expected JSON object from OAuth endpoint, got {type(data).__name__}"
        logger.error("[OAuth Error] %s", msg)
        raise OAuthError(msg)

    access_token = data.get("access_token")
    athlete = data.get("athlete")

    if not access_token:
        logger.error(
            "[OAuth Error] Response missing access_token from OAuth endpoint (keys=%s, body_length=%d)",
            sorted(data.keys()),
            len(body),
        )
        raise OAuthError("Response missing access_token from OAuth endpoint")

    if not isinstance(athlete, dict):
        logger.error(
            "[OAuth Error] Response missing or invalid athlete object from OAuth endpoint (keys=%s, body_length=%d)",
            sorted(data.keys()),
            len(body),
        )
        raise OAuthError("Response missing or invalid athlete object from OAuth endpoint")

    athlete_id = athlete.get("id")
    intervals_username = athlete.get("name") or "Athlete"

    if athlete_id is None or not str(athlete_id).strip():
        logger.error(
            "[OAuth Error] Athlete object missing id from OAuth endpoint (athlete_keys=%s, body_length=%d)",
            sorted(athlete.keys()),
            len(body),
        )
        raise OAuthError("Athlete object missing id from OAuth endpoint")

    clean_athlete_id = str(athlete_id).strip()

    logger.info(
        "[OAuth Success] Exchanged token for athlete_id=%s intervals_username=%s",
        clean_athlete_id,
        intervals_username,
    )

    return {
        "access_token": str(access_token),
        "athlete_id": clean_athlete_id,
        "intervals_username": str(intervals_username),
    }


def _get_registration_signing_key(domain: bytes = _NAME_TOKEN_DOMAIN) -> bytes:
    """Derive a fail-closed, domain-separated HMAC signing key from server secrets."""
    secret = (
        (config.INTERVALS_CLIENT_SECRET or "").strip()
        or (config.API_SIGNING_SECRET or "").strip()
        or (config.INTERVALS_WEBHOOK_SECRET or "").strip()
    )
    if not secret:
        raise RuntimeError(
            "At least one server secret (INTERVALS_CLIENT_SECRET, API_SIGNING_SECRET, "
            "or INTERVALS_WEBHOOK_SECRET) must be configured for OAuth signing"
        )
    return hmac.new(secret.encode("utf-8"), domain, hashlib.sha256).digest()


def _encode_signed_payload(payload: dict[str, Any], domain: bytes) -> str:
    """Encode a JSON payload as unpadded base64url signed with domain-separated HMAC-SHA256."""
    raw_json = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw_json).decode("ascii").rstrip("=")
    sig = hmac.new(
        _get_registration_signing_key(domain),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload_b64}.{sig}"


def _decode_signed_payload(token: str, domain: bytes) -> dict[str, Any] | None:
    """Verify and decode a signed base64url JSON payload, returning None on any failure."""
    if not isinstance(token, str) or not token or "." not in token:
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None
    payload_b64, sig = parts
    if not payload_b64 or not sig:
        return None

    try:
        signing_key = _get_registration_signing_key(domain)
    except RuntimeError:
        return None

    expected_sig = hmac.new(
        signing_key,
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_sig, sig):
        return None

    try:
        padded = payload_b64 + ("=" * (-len(payload_b64) % 4))
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        data = json.loads(decoded)
    except Exception:
        return None

    if not isinstance(data, dict):
        return None
    exp = data.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, int):
        return None
    if time.time() > exp:
        return None
    return data


def generate_name_token(athlete_id: str, ttl_seconds: int = 1800) -> str:
    """Generate a stateless HMAC-SHA256 token authorizing post-OAuth name submission."""
    clean_athlete_id = str(athlete_id or "").strip()
    if not clean_athlete_id:
        raise ValueError("athlete_id cannot be empty")
    return _encode_signed_payload(
        {"sub": clean_athlete_id, "exp": int(time.time()) + ttl_seconds},
        _NAME_TOKEN_DOMAIN,
    )


def verify_name_token(athlete_id: str, token: str) -> bool:
    """Verify the stateless HMAC-SHA256 token for post-OAuth name submission."""
    clean_athlete_id = str(athlete_id or "").strip()
    if not clean_athlete_id:
        return False
    data = _decode_signed_payload(token, _NAME_TOKEN_DOMAIN)
    return data is not None and data.get("sub") == clean_athlete_id


def generate_oauth_state(club_id: str, ttl_seconds: int = 600) -> tuple[str, str]:
    """Generate a signed OAuth CSRF state token and matching cookie nonce for a club."""
    clean_club = validate_club_id(club_id)
    nonce = secrets.token_urlsafe(24)
    state_token = _encode_signed_payload(
        {"club": clean_club, "nonce": nonce, "exp": int(time.time()) + ttl_seconds},
        _STATE_TOKEN_DOMAIN,
    )
    return state_token, nonce


def verify_oauth_state(state_token: str) -> tuple[str, str] | None:
    """Verify a signed OAuth CSRF state token and return (club_id, nonce) or None."""
    data = _decode_signed_payload(state_token, _STATE_TOKEN_DOMAIN)
    if data is None:
        return None
    raw_club = data.get("club")
    nonce = data.get("nonce")
    if not isinstance(raw_club, str) or not isinstance(nonce, str) or not nonce.strip():
        return None
    try:
        clean_club = validate_club_id(raw_club)
    except ValueError:
        return None
    return clean_club, nonce


def render_callback_html(
    success: bool,
    athlete_name: str = "",
    club_id: str = "",
    error_msg: str = "",
    intervals_username: str = "",
    athlete_id: str = "",
    name_token: str = "",
    show_name_form: bool = False,
    form_error: str = "",
) -> str:
    """
    Render a responsive, beautifully styled HTML confirmation page matching
    the dashboard teal design system tokens.

    Variables are sanitized with html.escape() to prevent XSS.
    """
    safe_name = html.escape(athlete_name or "", quote=True)
    safe_username = html.escape(intervals_username or "", quote=True)
    safe_club = html.escape(club_id or "default", quote=True)
    safe_athlete_id = html.escape(athlete_id or "", quote=True)
    safe_token = html.escape(name_token or "", quote=True)
    safe_error = html.escape(error_msg or "An unexpected error occurred during authorization.", quote=True)
    safe_form_error = html.escape(form_error or "", quote=True)
    safe_brand = html.escape((config.TITLE or "Activities Counter").strip() or "Activities Counter", quote=True)

    if success:
        status_badge = (
            '<div class="status-badge success">'
            '<svg class="icon" viewBox="0 0 20 20" fill="currentColor">'
            '<path fill-rule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clip-rule="evenodd"/>'
            '</svg>'
            '<span>Connected</span>'
            '</div>'
        )
        headline = "Registration Successful!"
        if show_name_form:
            display_account = safe_username or safe_name or "Athlete"
            description = (
                f"Your Intervals.icu account (<strong>{display_account}</strong>) is now linked to club "
                f"<strong>{safe_club}</strong>.<br>"
                "Please enter your name below so teammates recognize you on the leaderboard."
            )
            form_error_html = (
                f'<div class="error-text" style="margin-bottom: 14px;">{safe_form_error}</div>'
                if safe_form_error
                else ""
            )
            tip_box = (
                '<form method="POST" action="/oauth/name" class="name-form">'
                f"{form_error_html}"
                f'<input type="hidden" name="athlete_id" value="{safe_athlete_id}">'
                f'<input type="hidden" name="club_id" value="{safe_club}">'
                f'<input type="hidden" name="token" value="{safe_token}">'
                '<label for="athlete-name" class="form-label">Your Name</label>'
                '<input id="athlete-name" name="name" type="text" class="form-input" '
                f'value="{safe_name}" placeholder="e.g. Daniel Fernández" maxlength="80" required autocomplete="name">'
                '<button type="submit" class="submit-btn">Save Name</button>'
                "</form>"
            )
        else:
            display_name = safe_name or safe_username or "Athlete"
            account_note = (
                f" (Intervals.icu: <strong>{safe_username}</strong>)"
                if safe_name and safe_username and safe_name != safe_username
                else ""
            )
            description = (
                f"Welcome aboard, <strong>{display_name}</strong>!<br>"
                f"Your Intervals.icu account{account_note} is now linked to club <strong>{safe_club}</strong>. "
                "Your uploaded activities will automatically sync to the dashboard."
            )
            tip_box = (
                '<div class="tip-card">'
                '<div class="tip-title">⚡ How it works</div>'
                '<p class="tip-body">'
                'Upload or sync your rides and runs to Intervals.icu from your GPS device '
                '(Garmin, Wahoo, Polar, Suunto, Coros). Activities are automatically recorded '
                'on the team challenge board.'
                '</p>'
                '</div>'
            )
    else:
        status_badge = (
            '<div class="status-badge error">'
            '<svg class="icon" viewBox="0 0 20 20" fill="currentColor">'
            '<path fill-rule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clip-rule="evenodd"/>'
            '</svg>'
            '<span>Registration Failed</span>'
            '</div>'
        )
        headline = "Could Not Connect"
        description = f'<div class="error-text">{safe_error}</div>'
        tip_box = (
            '<div class="tip-card tip-error">'
            '<div class="tip-title">What should I do?</div>'
            '<p class="tip-body">'
            'Please request a fresh registration link from your club administrator or '
            'try authorizing the application again.'
            '</p>'
            '</div>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{"Registration Successful" if success else "Registration Failed"} - {safe_brand}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Racing+Sans+One&display=swap" rel="stylesheet">
  <style>
    :root {{
      --activum-teal: #62c0bb;
      --activum-teal-light: #82d0cc;
      --activum-teal-dark: #43aaa4;
      --activum-teal-glow: rgba(98, 192, 187, 0.25);
      --bg-primary: #f0f4f8;
      --bg-card: rgba(255, 255, 255, 0.92);
      --text-primary: #0f172a;
      --text-secondary: #475569;
      --text-muted: #94a3b8;
      --font-body: 'Inter', system-ui, -apple-system, sans-serif;
      --font-display: 'Racing Sans One', system-ui, sans-serif;
    }}

    * {{
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }}

    body {{
      font-family: var(--font-body);
      background-color: var(--bg-primary);
      background-image:
        radial-gradient(ellipse 60% 40% at 50% 0%, rgba(98, 192, 187, 0.18) 0%, transparent 70%),
        radial-gradient(ellipse 40% 30% at 85% 90%, rgba(67, 170, 164, 0.12) 0%, transparent 60%);
      color: var(--text-primary);
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px;
    }}

    .container {{
      width: 100%;
      max-width: 520px;
    }}

    .card {{
      background: var(--bg-card);
      backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px);
      border: 1px solid rgba(148, 163, 184, 0.25);
      border-radius: 24px;
      box-shadow: 0 12px 40px rgba(15, 23, 42, 0.08), 0 4px 12px rgba(98, 192, 187, 0.15);
      padding: 40px 32px;
      text-align: center;
    }}

    .status-badge {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 8px 18px;
      border-radius: 100px;
      font-size: 0.85rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      margin-bottom: 24px;
    }}

    .status-badge.success {{
      background: linear-gradient(135deg, var(--activum-teal-dark), var(--activum-teal));
      color: #ffffff;
      box-shadow: 0 4px 14px var(--activum-teal-glow);
    }}

    .status-badge.error {{
      background: #ef4444;
      color: #ffffff;
      box-shadow: 0 4px 14px rgba(239, 68, 68, 0.25);
    }}

    .icon {{
      width: 18px;
      height: 18px;
    }}

    h1 {{
      font-family: var(--font-display);
      font-size: 2.2rem;
      line-height: 1.15;
      color: var(--text-primary);
      margin-bottom: 16px;
      letter-spacing: 0.01em;
    }}

    .description {{
      font-size: 1.05rem;
      line-height: 1.6;
      color: var(--text-secondary);
      margin-bottom: 28px;
    }}

    .description strong {{
      color: var(--text-primary);
    }}

    .error-text {{
      background: #fef2f2;
      border: 1px solid #fecaca;
      color: #991b1b;
      padding: 14px 18px;
      border-radius: 12px;
      font-size: 0.95rem;
    }}

    .tip-card {{
      background: rgba(240, 244, 248, 0.7);
      border: 1px solid rgba(148, 163, 184, 0.2);
      border-radius: 16px;
      padding: 20px;
      text-align: left;
      margin-top: 12px;
    }}

    .tip-card.tip-error {{
      background: #fffaf0;
      border-color: #feebc8;
    }}

    .tip-title {{
      font-size: 0.82rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--text-secondary);
      margin-bottom: 8px;
    }}

    .tip-body {{
      font-size: 0.9rem;
      line-height: 1.5;
      color: var(--text-secondary);
    }}

    .name-form {{
      background: rgba(240, 244, 248, 0.7);
      border: 1px solid rgba(148, 163, 184, 0.25);
      border-radius: 16px;
      padding: 20px;
      text-align: left;
      margin-top: 12px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}

    .form-label {{
      font-size: 0.85rem;
      font-weight: 600;
      color: var(--text-primary);
    }}

    .form-input {{
      width: 100%;
      padding: 12px 14px;
      border-radius: 12px;
      border: 1px solid rgba(148, 163, 184, 0.45);
      background: #ffffff;
      font-family: var(--font-body);
      font-size: 1rem;
      color: var(--text-primary);
      outline: none;
      transition: border-color 0.15s ease, box-shadow 0.15s ease;
    }}

    .form-input:focus {{
      border-color: var(--activum-teal-dark);
      box-shadow: 0 0 0 3px var(--activum-teal-glow);
    }}

    .submit-btn {{
      width: 100%;
      padding: 12px 18px;
      border: none;
      border-radius: 12px;
      background: linear-gradient(135deg, var(--activum-teal-dark), var(--activum-teal));
      color: #ffffff;
      font-family: var(--font-body);
      font-size: 1rem;
      font-weight: 600;
      cursor: pointer;
      box-shadow: 0 4px 14px var(--activum-teal-glow);
      transition: transform 0.1s ease, opacity 0.15s ease;
    }}

    .submit-btn:hover {{
      opacity: 0.95;
    }}

    .submit-btn:active {{
      transform: translateY(1px);
    }}

    .footer {{
      margin-top: 24px;
      font-size: 0.8rem;
      color: var(--text-muted);
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      {status_badge}
      <h1>{headline}</h1>
      <div class="description">{description}</div>
      {tip_box}
      <div class="footer">{safe_brand} &bull; Intervals.icu Activities Counter</div>
    </div>
  </div>
</body>
</html>"""
