"""
api/intervals_oauth.py - Configurable OAuth HTTP Client for Intervals.icu
"""
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from api import api_config as config
from api.auth import (
    CLUB_ID_PATTERN,
    _get_registration_signing_key,
    generate_name_token,
    generate_oauth_state,
    validate_club_id,
    verify_name_token,
    verify_oauth_state,
)
from api.templates import (
    render_callback_html,
    render_oauth_error,
    render_oauth_name_form,
    render_oauth_success,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

__all__ = [
    "CLUB_ID_PATTERN",
    "OAuthError",
    "_get_registration_signing_key",
    "exchange_code_for_token",
    "generate_name_token",
    "generate_oauth_state",
    "render_callback_html",
    "render_oauth_error",
    "render_oauth_name_form",
    "render_oauth_success",
    "validate_club_id",
    "verify_name_token",
    "verify_oauth_state",
]


class OAuthError(Exception):
    """Exception raised when an OAuth exchange or validation fails."""
    pass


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
