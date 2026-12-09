"""
auth.py - Frontend HMAC-SHA256 signature, stateless Bearer tokens, and OAuth registration tokens.
"""
import base64
import hashlib
import hmac
import json
import math
import re
import secrets
import time
from typing import Any
from api import api_config as config

_BEARER_TOKEN_DOMAIN = b"almas-bearer-token-v1"
_MAX_TRACKED_NONCES = 10_000
_used_nonces: dict[str, float] = {}

CLUB_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_NAME_TOKEN_DOMAIN = b"oauth-name-token-v1"
_STATE_TOKEN_DOMAIN = b"oauth-state-token-v1"


def clear_tokens() -> None:
    """Helper to clear replay-protection nonce state during tests."""
    _used_nonces.clear()


def is_auth_enabled() -> bool:
    """
    Returns True if API_KEY and API_SIGNING_SECRET are both configured.
    If either is empty, auth is disabled (passthrough mode).
    """
    return bool(config.API_KEY and config.API_SIGNING_SECRET)


def _get_bearer_signing_key() -> bytes:
    """Derive a domain-separated HMAC key for stateless Bearer tokens."""
    secret = (config.API_SIGNING_SECRET or "").strip()
    if not secret:
        raise RuntimeError("API_SIGNING_SECRET must be configured to sign or verify Bearer tokens")
    return hmac.new(secret.encode("utf-8"), _BEARER_TOKEN_DOMAIN, hashlib.sha256).digest()


def verify_signature(api_key: str, timestamp: str, nonce: str, signature: str) -> bool:
    """
    Verifies that the API key matches, HMAC-SHA256(secret, f"{timestamp}.{nonce}")
    equals the provided signature within the allowed tolerance window, and the
    nonce has not already been used within the active tolerance window.
    """
    if not is_auth_enabled():
        return True

    if not api_key or not signature or not nonce or not str(nonce).strip():
        return False

    if not hmac.compare_digest(str(api_key), config.API_KEY):
        return False

    try:
        ts_float = float(timestamp)
    except (ValueError, TypeError):
        return False

    if not math.isfinite(ts_float):
        return False

    now = time.time()
    if abs(now - ts_float) > config.AUTH_TOLERANCE_SECONDS:
        return False

    message = f"{timestamp}.{nonce}".encode("utf-8")
    expected_sig = hmac.new(
        config.API_SIGNING_SECRET.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_sig, str(signature)):
        return False

    expired_nonces = [k for k, exp_ts in _used_nonces.items() if exp_ts <= now]
    for k in expired_nonces:
        del _used_nonces[k]

    if nonce in _used_nonces:
        return False

    if len(_used_nonces) >= _MAX_TRACKED_NONCES:
        _used_nonces.pop(next(iter(_used_nonces)), None)

    _used_nonces[nonce] = now + max(int(config.AUTH_TOLERANCE_SECONDS), 1)
    return True


def generate_token() -> tuple[str, int]:
    """
    Generates a stateless HMAC-SHA256 signed Bearer token (`<exp>.<nonce>.<sig>`)
    and returns (token, ttl_seconds).
    """
    ttl = int(config.TOKEN_TTL_SECONDS)
    exp = int(time.time()) + ttl
    nonce = secrets.token_hex(16)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(
        _get_bearer_signing_key(),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{sig}", ttl


def verify_token(token: str) -> bool:
    """
    Verifies a stateless HMAC-SHA256 Bearer token's signature and expiration.
    Returns True if valid, else False.
    """
    if not isinstance(token, str) or not token:
        return False

    parts = token.split(".")
    if len(parts) != 3:
        return False

    exp_str, nonce, sig = parts
    if not exp_str or not nonce or not sig:
        return False

    try:
        exp = int(exp_str)
    except ValueError:
        return False

    if time.time() > exp:
        return False

    try:
        signing_key = _get_bearer_signing_key()
    except RuntimeError:
        return False

    expected_sig = hmac.new(
        signing_key,
        f"{exp_str}.{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(expected_sig, sig)


def validate_club_id(club_id: str) -> str:
    """Validate and normalize a club identifier against format and optional allowlist."""
    cleaned = str(club_id or "").strip()
    if not CLUB_ID_PATTERN.fullmatch(cleaned):
        raise ValueError("Invalid club identifier")
    allowed_clubs = getattr(config, "ALLOWED_CLUBS", None) or []
    if allowed_clubs and cleaned not in allowed_clubs:
        raise ValueError("Club identifier is not allowed")
    return cleaned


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
