"""
handlers.py - Route handlers for the AWS Lambda Function URL API.
"""
import hmac
import json
import logging
import urllib.parse
from typing import Any

from api import api_config as config
from api import auth
from api import db
from api import http_utils
from api import intervals_oauth
from api import services
from api import templates
from api.intervals_oauth import OAuthError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def handle_oauth_start(
    query_params: dict[str, str],
    headers: dict[str, str],
    origin: str | None = None,
) -> dict[str, Any]:
    """
    Handles GET /oauth/start?club=<club_id>.
    Validates club_id, generates a signed OAuth CSRF state token + matching
    HttpOnly SameSite=Lax cookie, and redirects to Intervals.icu /oauth/authorize.
    """
    raw_club = (query_params.get("club") or "default").strip()
    try:
        club_id = auth.validate_club_id(raw_club)
    except ValueError:
        logger.warning("[OAuth Start] Invalid club parameter rejected")
        html = templates.render_oauth_error(
            club_id="default",
            error_msg="Invalid club identifier. Please request a valid registration link.",
        )
        return http_utils.make_html_response(400, html, origin)

    client_id = (config.INTERVALS_CLIENT_ID or "").strip()
    if not client_id:
        logger.error("[OAuth Start] INTERVALS_CLIENT_ID is not configured")
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="OAuth registration is not configured. Please contact your club administrator.",
        )
        return http_utils.make_html_response(500, html, origin)

    host = str(headers.get("host") or "").strip()
    if not host:
        logger.warning("[OAuth Start] Missing Host header")
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="Unable to determine callback URL.",
        )
        return http_utils.make_html_response(400, html, origin)

    is_https = http_utils.is_https_request(headers)
    scheme = "https" if is_https else "http"
    redirect_uri = f"{scheme}://{host}/oauth/callback"

    try:
        signed_state, csrf_nonce = auth.generate_oauth_state(club_id)
    except Exception:
        logger.exception("[OAuth Start] Failed generating signed OAuth state")
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="OAuth registration is temporarily unavailable. Please try again later.",
        )
        return http_utils.make_html_response(500, html, origin)

    oauth_base = (config.INTERVALS_OAUTH_BASE_URL or config.DEFAULT_INTERVALS_OAUTH_BASE_URL).rstrip("/")
    authorize_qs = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "ACTIVITY:READ",
        "state": signed_state,
    })
    authorize_url = f"{oauth_base}/oauth/authorize?{authorize_qs}"

    cookie_parts = [
        f"oauth_state={csrf_nonce}",
        "HttpOnly",
        "SameSite=Lax",
        "Path=/oauth/callback",
        "Max-Age=600",
    ]
    if is_https:
        cookie_parts.append("Secure")

    return {
        "statusCode": 302,
        "headers": {
            "Location": authorize_url,
            "Set-Cookie": "; ".join(cookie_parts),
            "Cache-Control": "no-store",
            **http_utils.make_cors_headers(origin),
        },
        "body": "",
    }


def handle_oauth_callback(
    query_params: dict[str, str],
    headers: dict[str, str] | None = None,
    origin: str | None = None,
) -> dict[str, Any]:
    """
    Handles GET /oauth/callback.
    1. Checks for error=access_denied or missing code -> 400 HTML response.
    2. Verifies signed CSRF state parameter and matching HttpOnly oauth_state cookie.
    3. Exchanges code for access token via Intervals.icu OAuth endpoint.
    4. Saves athlete atomically to DynamoDB (without persisting access_token).
    5. Clears single-use oauth_state cookie and returns 200 OK HTML confirmation page.
    """
    req_headers = headers or {}
    raw_state = query_params.get("state") or ""
    verified_state = auth.verify_oauth_state(raw_state)
    display_club = verified_state[0] if verified_state else "default"

    error_param = query_params.get("error")
    code = query_params.get("code")

    if error_param:
        msg = (
            "Access was denied by the user. Authorization was cancelled."
            if error_param == "access_denied"
            else f"Authorization failed: {error_param}"
        )
        logger.warning("[OAuth Callback] Error parameter received: %s (club_id=%s)", msg, display_club)
        html = templates.render_oauth_error(club_id=display_club, error_msg=msg)
        return http_utils.make_html_response(400, html, origin)

    if not code:
        msg = "Missing authorization code in callback parameters."
        logger.warning("[OAuth Callback] %s (club_id=%s)", msg, display_club)
        html = templates.render_oauth_error(club_id=display_club, error_msg=msg)
        return http_utils.make_html_response(400, html, origin)

    if verified_state is None:
        logger.warning("[OAuth Callback] Invalid or expired OAuth state parameter")
        html = templates.render_oauth_error(
            club_id="default",
            error_msg="Invalid or expired authorization session. Please start registration again.",
        )
        return http_utils.make_html_response(400, html, origin)

    club_id, expected_nonce = verified_state
    cookies = http_utils.parse_cookies(str(req_headers.get("cookie") or ""))
    cookie_nonce = str(cookies.get("oauth_state") or "")
    if not cookie_nonce or not hmac.compare_digest(cookie_nonce, expected_nonce):
        logger.warning("[OAuth Callback] Missing or mismatched oauth_state CSRF cookie (club_id=%s)", club_id)
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="Invalid or expired authorization session. Please start registration again.",
        )
        return http_utils.make_html_response(400, html, origin)

    try:
        token_data = intervals_oauth.exchange_code_for_token(code)
    except OAuthError as err:
        logger.error("[OAuth Callback] Token exchange failed for club_id=%s: %s", club_id, err)
        html = templates.render_oauth_error(club_id=club_id, error_msg=str(err))
        return http_utils.make_html_response(400, html, origin)
    except Exception as err:
        logger.exception("[OAuth Callback] Unexpected error during token exchange for club_id=%s: %s", club_id, err)
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="Unable to complete authorization due to an internal error. Please try again.",
        )
        return http_utils.make_html_response(500, html, origin)

    athlete_id = token_data["athlete_id"]
    intervals_username = token_data["intervals_username"]

    try:
        saved_athlete = db.save_athlete(
            athlete_id=athlete_id,
            intervals_username=intervals_username,
            club_id=club_id,
        )
        logger.info(
            "[OAuth Callback] Saved athlete_id=%s intervals_username=%s to club_id=%s",
            athlete_id,
            intervals_username,
            club_id,
        )
    except Exception as err:
        logger.exception(
            "[OAuth Callback] Failed saving athlete_id=%s to DynamoDB (table=%s, region=%s): %s",
            athlete_id,
            config.ATHLETES_TABLE_NAME,
            config.AWS_REGION,
            err,
        )
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="Unable to complete registration right now. Please try again later.",
        )
        return http_utils.make_html_response(500, html, origin)

    name_token = auth.generate_name_token(athlete_id)
    html = templates.render_oauth_name_form(
        athlete_id=athlete_id,
        club_id=club_id,
        name_token=name_token,
        intervals_username=intervals_username,
        athlete_name=saved_athlete.get("name", ""),
    )

    clear_cookie_parts = [
        "oauth_state=",
        "HttpOnly",
        "SameSite=Lax",
        "Path=/oauth/callback",
        "Max-Age=0",
    ]
    if http_utils.is_https_request(req_headers):
        clear_cookie_parts.append("Secure")

    return http_utils.make_html_response(
        200,
        html,
        origin,
        extra_headers={
            "Set-Cookie": "; ".join(clear_cookie_parts),
            "Cache-Control": "no-store",
        },
    )


def handle_oauth_name(
    body_str: str,
    headers: dict[str, str],
    origin: str | None = None,
) -> dict[str, Any]:
    """
    Handles POST /oauth/name.
    Validates the signed registration token, saves the athlete's custom display
    name under 'name' in DynamoDB (keeping 'intervals_username' intact), and
    renders the final HTML confirmation page.
    """
    try:
        form_data = http_utils.parse_form_or_json_body(body_str, headers)
    except Exception:
        html = templates.render_oauth_error(error_msg="Invalid form submission payload.")
        return http_utils.make_html_response(400, html, origin)

    athlete_id = str(form_data.get("athlete_id") or "").strip()
    raw_club_id = str(form_data.get("club_id") or "").strip() or "default"
    try:
        club_id = auth.validate_club_id(raw_club_id)
    except ValueError:
        html = templates.render_oauth_error(
            club_id="default",
            error_msg="Invalid club identifier.",
        )
        return http_utils.make_html_response(400, html, origin)

    token = str(form_data.get("token") or "").strip()
    raw_name = str(form_data.get("name") or "")

    if not auth.verify_name_token(athlete_id, token):
        logger.warning("[OAuth Name] Invalid or expired name token for athlete_id=%s", athlete_id or "<empty>")
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="Your registration link or session has expired. Please reconnect with Intervals.icu.",
        )
        return http_utils.make_html_response(403, html, origin)

    athlete = db.get_athlete(athlete_id)
    if not athlete:
        logger.warning("[OAuth Name] Athlete not found for athlete_id=%s", athlete_id)
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="Athlete registration not found. Please reconnect with Intervals.icu.",
        )
        return http_utils.make_html_response(404, html, origin)

    intervals_username = str(athlete.get("intervals_username") or athlete.get("athlete_name") or "")
    clean_name = raw_name.strip()

    if not clean_name or len(clean_name) > 80:
        html = templates.render_oauth_name_form(
            athlete_id=athlete_id,
            club_id=club_id,
            name_token=token,
            intervals_username=intervals_username,
            athlete_name=clean_name[:80],
            form_error="Please enter a valid name (1 to 80 characters).",
        )
        return http_utils.make_html_response(400, html, origin)

    try:
        updated = db.update_athlete_name(athlete_id=athlete_id, name=clean_name)
    except Exception as err:
        logger.exception(
            "[OAuth Name] Failed updating name for athlete_id=%s in DynamoDB: %s",
            athlete_id,
            err,
        )
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="Unable to save your display name right now. Please try again later.",
        )
        return http_utils.make_html_response(500, html, origin)

    if not updated:
        html = templates.render_oauth_error(
            club_id=club_id,
            error_msg="Athlete registration not found. Please reconnect with Intervals.icu.",
        )
        return http_utils.make_html_response(404, html, origin)

    logger.info(
        "[OAuth Name] Saved display name for athlete_id=%s (intervals_username=%s) -> name=%s",
        athlete_id,
        intervals_username,
        clean_name,
    )

    html = templates.render_oauth_success(
        athlete_name=clean_name,
        intervals_username=str(updated.get("intervals_username") or intervals_username),
        club_id=club_id,
    )
    return http_utils.make_html_response(200, html, origin)


def handle_webhook(body_str: str, origin: str | None = None) -> dict[str, Any]:
    """
    Handles POST /webhook.
    1. Parses JSON payload.
    2. Verifies secret against config.INTERVALS_WEBHOOK_SECRET using hmac.compare_digest.
    3. Iterates over events with per-request athlete memoization.
    4. Returns 200 OK {"status": "ok", "processed": processed_count, "saved": saved_count, "errors": errors_count}.
    """
    if not body_str:
        return http_utils.make_response(400, {"error": "Malformed JSON: empty body"}, origin)

    try:
        payload = json.loads(body_str)
    except Exception as e:
        return http_utils.make_response(400, {"error": f"Malformed JSON: {e}"}, origin)

    if not isinstance(payload, dict):
        return http_utils.make_response(400, {"error": "Malformed JSON: payload must be a JSON object"}, origin)

    secret = str(payload.get("secret") or "")
    configured_secret = str(config.INTERVALS_WEBHOOK_SECRET or "")

    if not configured_secret or not hmac.compare_digest(secret, configured_secret):
        logger.warning("[Webhook] Unauthorized webhook attempt (secret mismatch or unset)")
        return http_utils.make_response(401, {"error": "Unauthorized"}, origin)

    events = payload.get("events")
    if not isinstance(events, list):
        events = []

    processed_count = 0
    saved_count = 0
    errors_count = 0
    athlete_cache: dict[str, dict | None] = {}

    for event in events:
        if not isinstance(event, dict):
            continue

        if event.get("type") != "ACTIVITY_UPLOADED":
            continue

        activity_data = event.get("activity")
        if not isinstance(activity_data, dict):
            continue

        raw_activity_id = activity_data.get("id")
        if raw_activity_id is None or str(raw_activity_id).strip() == "":
            continue

        raw_athlete_id = event.get("athlete_id")
        if raw_athlete_id is None or str(raw_athlete_id).strip() == "":
            continue
        athlete_id = str(raw_athlete_id).strip()

        processed_count += 1

        try:
            if athlete_id in athlete_cache:
                athlete = athlete_cache[athlete_id]
            else:
                athlete = db.get_athlete(athlete_id)
                athlete_cache[athlete_id] = athlete

            if not athlete:
                logger.info("[Webhook] Skipping activity_id=%s for unregistered athlete_id=%s", raw_activity_id, athlete_id)
                continue

            athlete_name = db.get_athlete_display_name(athlete)
            clubs = athlete.get("clubs", [])

            is_new = db.save_activity(
                activity=activity_data,
                athlete_id=athlete_id,
                athlete_name=athlete_name,
                clubs=clubs,
            )
            if is_new:
                saved_count += 1
        except ValueError as err:
            errors_count += 1
            logger.warning(
                "[Webhook] Invalid activity payload skipped (activity_id=%s, athlete_id=%s): %s",
                raw_activity_id,
                athlete_id,
                err,
            )
        except Exception:
            errors_count += 1
            logger.exception(
                "[Webhook] Unexpected error processing activity_id=%s for athlete_id=%s",
                raw_activity_id,
                athlete_id,
            )

    return http_utils.make_response(
        200,
        {
            "status": "ok",
            "processed": processed_count,
            "saved": saved_count,
            "errors": errors_count,
        },
        origin,
    )


def handle_auth_token(headers: dict[str, str], origin: str | None = None) -> dict[str, Any]:
    """
    Handles POST /auth/token.
    Performs HMAC-SHA256 handshake or passthrough if auth disabled.
    """
    if not auth.is_auth_enabled():
        return http_utils.make_response(200, {"token": "passthrough", "ttl": 999999}, origin)

    api_key = headers.get("x-api-key", "")
    timestamp = headers.get("x-timestamp", "")
    nonce = headers.get("x-nonce", "")
    signature = headers.get("x-signature", "")

    if not auth.verify_signature(api_key, timestamp, nonce, signature):
        return http_utils.make_response(401, {"error": "Invalid signature or expired request"}, origin)

    token, ttl = auth.generate_token()
    return http_utils.make_response(200, {"token": token, "ttl": ttl}, origin)


def handle_dashboard(
    headers: dict[str, str],
    query_params: dict[str, str],
    origin: str | None = None,
) -> dict[str, Any]:
    """
    Handles GET /.
    Verifies Bearer token if auth enabled and returns aggregated dashboard data.
    """
    auth_enabled = auth.is_auth_enabled()
    if auth_enabled:
        auth_header = headers.get("authorization", "")
        if not auth_header.startswith("Bearer "):
            return http_utils.make_response(401, {"error": "Missing or invalid Authorization header"}, origin)
        token = auth_header[7:].strip()
        if not auth.verify_token(token):
            return http_utils.make_response(401, {"error": "Invalid or expired Bearer token"}, origin)

    club_param = query_params.get("club")
    data = services.build_dashboard_data(club_filter=club_param)
    cache_control = (
        http_utils.DASHBOARD_PRIVATE_CACHE_CONTROL
        if auth_enabled
        else http_utils.DASHBOARD_PUBLIC_CACHE_CONTROL
    )
    return http_utils.make_response(200, data, origin, extra_headers={"Cache-Control": cache_control})
