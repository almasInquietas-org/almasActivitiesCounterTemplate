"""
backend_source.py - AWS Lambda Function URL Router & Local Dev Server.

Routes:
  - GET  /               -> Dashboard data (JSON)
  - POST /auth/token     -> HMAC-SHA256 handshake for frontend Bearer token
  - GET  /oauth/start    -> Initiate Intervals.icu OAuth flow with CSRF state cookie
  - GET  /oauth/callback -> Intervals.icu OAuth callback & athlete registration (HTML)
  - POST /oauth/name     -> Save athlete display name after OAuth registration (HTML)
  - POST /webhook        -> Ingestion of real-time ACTIVITY_UPLOADED webhooks
"""
import base64
import binascii
import hmac
from http.cookies import SimpleCookie
import json
import logging
import sys
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

# Ensure compatibility when packaged directly at the root of an AWS Lambda zip
if 'api' not in sys.modules:
    import types
    _api_pkg = types.ModuleType('api')
    _api_pkg.__path__ = [str(Path(__file__).resolve().parent)]
    sys.modules['api'] = _api_pkg

from api import api_config as config
from api import auth
from api import db
from api import intervals_oauth
from api import rate_limiter
from api import services
from api.intervals_oauth import OAuthError
from api.utils import DecimalEncoder

# Configure root and module loggers so AWS Lambda CloudWatch captures INFO+ logs
_root_logger = logging.getLogger()
if _root_logger.level == logging.NOTSET or _root_logger.level > logging.INFO:
    _root_logger.setLevel(logging.INFO)
if not _root_logger.handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

SENSITIVE_HEADERS = frozenset({
    "authorization",
    "proxy-authorization",
    "x-api-key",
    "x-signature",
    "cookie",
    "set-cookie",
})

SENSITIVE_QUERY_PARAMS = frozenset({
    "code",
    "token",
    "state",
    "access_token",
    "client_secret",
    "secret",
    "api_key",
})


def _redact_mapping(
    mapping: dict[str, Any] | None,
    sensitive_keys: frozenset[str],
) -> dict[str, Any]:
    """Return a shallow copy of mapping with sensitive keys replaced by '[REDACTED]'."""
    if not mapping:
        return {}
    return {
        str(k): ("[REDACTED]" if str(k).lower() in sensitive_keys else v)
        for k, v in mapping.items()
    }


def _log_request(parsed: dict[str, Any], request_id: str = "") -> None:
    """Logs incoming HTTP request metadata with sensitive headers and query parameters redacted."""
    body_length = len(parsed.get("body") or "")
    logger.info(
        "[API Request] %s %s | request_id=%s | client_ip=%s | query_params=%s | headers=%s | body_length=%d",
        parsed.get("method"),
        parsed.get("path"),
        request_id,
        parsed.get("client_ip"),
        json.dumps(_redact_mapping(parsed.get("query_params"), SENSITIVE_QUERY_PARAMS)),
        json.dumps(_redact_mapping(parsed.get("headers"), SENSITIVE_HEADERS)),
        body_length,
    )


def _log_response(
    method: str,
    path: str,
    response: dict[str, Any],
    duration_ms: float | None = None,
    request_id: str = "",
) -> None:
    """Logs outgoing HTTP response metadata without exposing response bodies."""
    status_code = response.get("statusCode")
    headers = response.get("headers") or {}
    body_length = len(str(response.get("body") or ""))
    content_type = str(headers.get("Content-Type") or headers.get("content-type") or "")
    redacted_headers = _redact_mapping(headers, SENSITIVE_HEADERS)
    duration_str = f"{duration_ms:.2f}" if duration_ms is not None else "n/a"

    log_fn = logger.warning if (status_code and int(status_code) >= 400) else logger.info
    log_fn(
        "[API Response] %s %s -> status=%s | request_id=%s | duration_ms=%s | content_type=%s | headers=%s | body_length=%d",
        method,
        path,
        status_code,
        request_id,
        duration_str,
        content_type,
        json.dumps(redacted_headers),
        body_length,
    )


def _make_cors_headers(origin: str | None = None) -> dict[str, str]:
    """Generates CORS headers based on request origin and config, failing closed when restricted."""
    allowed = config.CORS_ALLOWED_ORIGINS or []
    headers: dict[str, str] = {
        "Access-Control-Allow-Headers": "Content-Type,Authorization,x-api-key,x-timestamp,x-nonce,x-signature",
        "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    }

    if "*" in allowed:
        headers["Access-Control-Allow-Origin"] = "*"
    else:
        headers["Vary"] = "Origin"
        if origin and origin in allowed:
            headers["Access-Control-Allow-Origin"] = origin

    return headers


DASHBOARD_PUBLIC_CACHE_CONTROL = "public, max-age=30, stale-while-revalidate=60"
DASHBOARD_PRIVATE_CACHE_CONTROL = "private, max-age=30"


def _make_response(
    status_code: int,
    body_dict: dict[str, Any],
    origin: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Helper to create standardized JSON responses."""
    headers = {
        "Content-Type": "application/json",
        **_make_cors_headers(origin),
    }
    if extra_headers:
        headers.update(extra_headers)
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(body_dict, cls=DecimalEncoder),
    }


def _make_html_response(
    status_code: int,
    html_body: str,
    origin: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Helper to create standardized HTML responses."""
    headers = {
        "Content-Type": "text/html; charset=utf-8",
        **_make_cors_headers(origin),
    }
    if extra_headers:
        headers.update(extra_headers)
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": html_body,
    }


def _parse_cookies(cookie_header: str) -> dict[str, str]:
    """Parse an HTTP Cookie header into a name -> value dictionary."""
    if not cookie_header:
        return {}
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header)
    except Exception:
        return {}
    return {name: morsel.value for name, morsel in cookie.items()}


def _is_https_request(headers: dict[str, str]) -> bool:
    """Return True when the request arrived over HTTPS (defaulting True outside localhost)."""
    proto = str(headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto:
        return proto == "https"
    host = str(headers.get("host") or "").split(":")[0].strip().lower()
    return host not in ("localhost", "127.0.0.1", "::1", "[::1]")


def _parse_event(event: dict[str, Any]) -> dict[str, Any]:
    """
    Extract method, path, query parameters, headers, client IP, and decoded body
    from both Lambda Function URL v1.0 and v2.0 payloads.
    """
    request_ctx = event.get("requestContext") or {}
    http_ctx = request_ctx.get("http") or {}

    # Method
    method = http_ctx.get("method") or event.get("httpMethod") or "GET"
    method = method.upper()

    # Path
    path = event.get("rawPath") or event.get("path") or "/"

    # Query string parameters
    query_params = event.get("queryStringParameters") or {}

    # Headers (normalized to lowercase keys; coerce None values to "")
    raw_headers = event.get("headers") or {}
    headers = {str(k).lower(): ("" if v is None else str(v)) for k, v in raw_headers.items()}

    # Client IP
    client_ip = (
        http_ctx.get("sourceIp")
        or request_ctx.get("identity", {}).get("sourceIp")
        or "0.0.0.0"
    )

    # Body decoding
    raw_body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        if raw_body == "":
            body = ""
        else:
            try:
                body = base64.b64decode(raw_body, validate=True).decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError, TypeError) as err:
                raise BadRequestError("Invalid base64-encoded request body") from err
    else:
        body = str(raw_body)

    return {
        "method": method,
        "path": path,
        "query_params": query_params,
        "headers": headers,
        "client_ip": client_ip,
        "body": body,
    }


def _handle_oauth_start(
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
        club_id = intervals_oauth.validate_club_id(raw_club)
    except ValueError:
        logger.warning("[OAuth Start] Invalid club parameter rejected")
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id="default",
            error_msg="Invalid club identifier. Please request a valid registration link.",
        )
        return _make_html_response(400, html, origin)

    client_id = (config.INTERVALS_CLIENT_ID or "").strip()
    if not client_id:
        logger.error("[OAuth Start] INTERVALS_CLIENT_ID is not configured")
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="OAuth registration is not configured. Please contact your club administrator.",
        )
        return _make_html_response(500, html, origin)

    host = str(headers.get("host") or "").strip()
    if not host:
        logger.warning("[OAuth Start] Missing Host header")
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="Unable to determine callback URL.",
        )
        return _make_html_response(400, html, origin)

    is_https = _is_https_request(headers)
    scheme = "https" if is_https else "http"
    redirect_uri = f"{scheme}://{host}/oauth/callback"

    try:
        signed_state, csrf_nonce = intervals_oauth.generate_oauth_state(club_id)
    except Exception:
        logger.exception("[OAuth Start] Failed generating signed OAuth state")
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="OAuth registration is temporarily unavailable. Please try again later.",
        )
        return _make_html_response(500, html, origin)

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
            **_make_cors_headers(origin),
        },
        "body": "",
    }


def _handle_oauth_callback(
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
    verified_state = intervals_oauth.verify_oauth_state(raw_state)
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
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=display_club,
            error_msg=msg,
        )
        return _make_html_response(400, html, origin)

    if not code:
        msg = "Missing authorization code in callback parameters."
        logger.warning("[OAuth Callback] %s (club_id=%s)", msg, display_club)
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=display_club,
            error_msg=msg,
        )
        return _make_html_response(400, html, origin)

    if verified_state is None:
        logger.warning("[OAuth Callback] Invalid or expired OAuth state parameter")
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id="default",
            error_msg="Invalid or expired authorization session. Please start registration again.",
        )
        return _make_html_response(400, html, origin)

    club_id, expected_nonce = verified_state
    cookies = _parse_cookies(str(req_headers.get("cookie") or ""))
    cookie_nonce = str(cookies.get("oauth_state") or "")
    if not cookie_nonce or not hmac.compare_digest(cookie_nonce, expected_nonce):
        logger.warning("[OAuth Callback] Missing or mismatched oauth_state CSRF cookie (club_id=%s)", club_id)
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="Invalid or expired authorization session. Please start registration again.",
        )
        return _make_html_response(400, html, origin)

    try:
        token_data = intervals_oauth.exchange_code_for_token(code)
    except OAuthError as err:
        logger.error("[OAuth Callback] Token exchange failed for club_id=%s: %s", club_id, err)
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg=str(err),
        )
        return _make_html_response(400, html, origin)
    except Exception as err:
        logger.exception("[OAuth Callback] Unexpected error during token exchange for club_id=%s: %s", club_id, err)
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="Unable to complete authorization due to an internal error. Please try again.",
        )
        return _make_html_response(500, html, origin)

    # Save athlete to database (never persist plaintext third-party access_token)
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
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="Unable to complete registration right now. Please try again later.",
        )
        return _make_html_response(500, html, origin)

    name_token = intervals_oauth.generate_name_token(athlete_id)
    html = intervals_oauth.render_callback_html(
        success=True,
        athlete_name=saved_athlete.get("name", ""),
        intervals_username=intervals_username,
        club_id=club_id,
        athlete_id=athlete_id,
        name_token=name_token,
        show_name_form=True,
    )

    clear_cookie_parts = [
        "oauth_state=",
        "HttpOnly",
        "SameSite=Lax",
        "Path=/oauth/callback",
        "Max-Age=0",
    ]
    if _is_https_request(req_headers):
        clear_cookie_parts.append("Secure")

    return _make_html_response(
        200,
        html,
        origin,
        extra_headers={
            "Set-Cookie": "; ".join(clear_cookie_parts),
            "Cache-Control": "no-store",
        },
    )


def _parse_name_payload(body_str: str, headers: dict[str, str]) -> dict[str, str]:
    """Parse POST /oauth/name body from application/x-www-form-urlencoded or application/json."""
    content_type = str(headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        data = json.loads(body_str or "{}")
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return {str(k): str(v) if v is not None else "" for k, v in data.items()}

    parsed_qs = urllib.parse.parse_qs(body_str or "", keep_blank_values=True)
    return {k: vals[0] if vals else "" for k, vals in parsed_qs.items()}


def _handle_oauth_name(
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
        form_data = _parse_name_payload(body_str, headers)
    except Exception:
        html = intervals_oauth.render_callback_html(
            success=False,
            error_msg="Invalid form submission payload.",
        )
        return _make_html_response(400, html, origin)

    athlete_id = str(form_data.get("athlete_id") or "").strip()
    raw_club_id = str(form_data.get("club_id") or "").strip() or "default"
    try:
        club_id = intervals_oauth.validate_club_id(raw_club_id)
    except ValueError:
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id="default",
            error_msg="Invalid club identifier.",
        )
        return _make_html_response(400, html, origin)

    token = str(form_data.get("token") or "").strip()
    raw_name = str(form_data.get("name") or "")

    if not intervals_oauth.verify_name_token(athlete_id, token):
        logger.warning("[OAuth Name] Invalid or expired name token for athlete_id=%s", athlete_id or "<empty>")
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="Your registration link or session has expired. Please reconnect with Intervals.icu.",
        )
        return _make_html_response(403, html, origin)

    athlete = db.get_athlete(athlete_id)
    if not athlete:
        logger.warning("[OAuth Name] Athlete not found for athlete_id=%s", athlete_id)
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="Athlete registration not found. Please reconnect with Intervals.icu.",
        )
        return _make_html_response(404, html, origin)

    intervals_username = str(athlete.get("intervals_username") or athlete.get("athlete_name") or "")
    clean_name = raw_name.strip()

    if not clean_name or len(clean_name) > 80:
        html = intervals_oauth.render_callback_html(
            success=True,
            athlete_name=clean_name[:80],
            intervals_username=intervals_username,
            club_id=club_id,
            athlete_id=athlete_id,
            name_token=token,
            show_name_form=True,
            form_error="Please enter a valid name (1 to 80 characters).",
        )
        return _make_html_response(400, html, origin)

    try:
        updated = db.update_athlete_name(athlete_id=athlete_id, name=clean_name)
    except Exception as err:
        logger.exception(
            "[OAuth Name] Failed updating name for athlete_id=%s in DynamoDB: %s",
            athlete_id,
            err,
        )
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="Unable to save your display name right now. Please try again later.",
        )
        return _make_html_response(500, html, origin)

    if not updated:
        html = intervals_oauth.render_callback_html(
            success=False,
            club_id=club_id,
            error_msg="Athlete registration not found. Please reconnect with Intervals.icu.",
        )
        return _make_html_response(404, html, origin)

    logger.info(
        "[OAuth Name] Saved display name for athlete_id=%s (intervals_username=%s) -> name=%s",
        athlete_id,
        intervals_username,
        clean_name,
    )

    html = intervals_oauth.render_callback_html(
        success=True,
        athlete_name=clean_name,
        intervals_username=str(updated.get("intervals_username") or intervals_username),
        club_id=club_id,
        show_name_form=False,
    )
    return _make_html_response(200, html, origin)


def _handle_webhook(body_str: str, origin: str | None = None) -> dict[str, Any]:
    """
    Handles POST /webhook.
    1. Parses JSON payload.
    2. Verifies secret against config.INTERVALS_WEBHOOK_SECRET using hmac.compare_digest.
    3. Iterates over events:
       - Only processes event['type'] == 'ACTIVITY_UPLOADED' with a dict activity.
       - Looks up athlete via db.get_athlete(athlete_id). Skips if not found.
       - Saves activity via db.save_activity(event['activity'], athlete_id, athlete_name, clubs).
    4. Returns 200 OK {"status": "ok", "processed": processed_count, "saved": saved_count}.
    """
    if not body_str:
        return _make_response(400, {"error": "Malformed JSON: empty body"}, origin)

    try:
        payload = json.loads(body_str)
    except Exception as e:
        return _make_response(400, {"error": f"Malformed JSON: {e}"}, origin)

    if not isinstance(payload, dict):
        return _make_response(400, {"error": "Malformed JSON: payload must be a JSON object"}, origin)

    secret = str(payload.get("secret") or "")
    configured_secret = str(config.INTERVALS_WEBHOOK_SECRET or "")

    # If webhook secret is empty/unset in config or does not match payload secret -> 401
    if not configured_secret or not hmac.compare_digest(secret, configured_secret):
        logger.warning("[Webhook] Unauthorized webhook attempt (secret mismatch or unset)")
        return _make_response(401, {"error": "Unauthorized"}, origin)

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
                # Unknown athlete registered elsewhere or deleted, skip gracefully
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

    return _make_response(
        200,
        {
            "status": "ok",
            "processed": processed_count,
            "saved": saved_count,
            "errors": errors_count,
        },
        origin,
    )


def _handle_auth_token(headers: dict[str, str], origin: str | None = None) -> dict[str, Any]:
    """
    Handles POST /auth/token.
    Performs HMAC-SHA256 handshake or passthrough if auth disabled.
    """
    if not auth.is_auth_enabled():
        return _make_response(200, {"token": "passthrough", "ttl": 999999}, origin)

    api_key = headers.get("x-api-key", "")
    timestamp = headers.get("x-timestamp", "")
    nonce = headers.get("x-nonce", "")
    signature = headers.get("x-signature", "")

    if not auth.verify_signature(api_key, timestamp, nonce, signature):
        return _make_response(401, {"error": "Invalid signature or expired request"}, origin)

    token, ttl = auth.generate_token()
    return _make_response(200, {"token": token, "ttl": ttl}, origin)


def _handle_dashboard(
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
            return _make_response(401, {"error": "Missing or invalid Authorization header"}, origin)
        token = auth_header[7:].strip()
        if not auth.verify_token(token):
            return _make_response(401, {"error": "Invalid or expired Bearer token"}, origin)

    club_param = query_params.get("club")
    data = services.build_dashboard_data(club_filter=club_param)
    cache_control = DASHBOARD_PRIVATE_CACHE_CONTROL if auth_enabled else DASHBOARD_PUBLIC_CACHE_CONTROL
    return _make_response(200, data, origin, extra_headers={"Cache-Control": cache_control})


class BadRequestError(Exception):
    """Exception raised when an incoming Lambda event payload cannot be parsed."""
    pass


def process_activities(event: dict[str, Any], context: object = None) -> dict[str, Any]:
    """
    Main AWS Lambda entry point for Function URLs.
    Dispatches requests to corresponding handler functions.
    """
    start_time = time.monotonic()
    request_id = (
        getattr(context, "aws_request_id", None)
        or (event.get("requestContext") or {}).get("requestId")
        or uuid.uuid4().hex[:12]
    )

    try:
        parsed = _parse_event(event)
    except BadRequestError as err:
        request_ctx = event.get("requestContext") or {}
        http_ctx = request_ctx.get("http") or {}
        raw_method = str(http_ctx.get("method") or event.get("httpMethod") or "GET").upper()
        raw_path = (event.get("rawPath") or event.get("path") or "/").rstrip("/") or "/"
        raw_headers = event.get("headers") or {}
        origin = next(
            (str(v) for k, v in raw_headers.items() if str(k).lower() == "origin" and v is not None),
            None,
        )
        logger.warning("[API Bad Request] %s %s (request_id=%s): %s", raw_method, raw_path, request_id, err)
        response = _make_response(400, {"error": str(err)}, origin)
        duration_ms = round((time.monotonic() - start_time) * 1000, 2)
        _log_response(raw_method, raw_path, response, duration_ms=duration_ms, request_id=request_id)
        return response

    method = parsed["method"]
    path = parsed["path"].rstrip("/")
    if not path:
        path = "/"
    parsed["path"] = path

    _log_request(parsed, request_id=request_id)

    origin = parsed["headers"].get("origin")
    client_ip = parsed["client_ip"]

    try:
        # Handle CORS preflight and webhook ingestion before user-facing per-IP rate limiting
        if method == "OPTIONS":
            response = {
                "statusCode": 204,
                "headers": _make_cors_headers(origin),
                "body": "",
            }
        # Route: POST /webhook
        elif method == "POST" and path == "/webhook":
            response = _handle_webhook(parsed["body"], origin)
        # Rate limiting check for user-facing routes
        elif rate_limiter.is_rate_limited(client_ip):
            response = _make_response(429, {"error": "Too Many Requests"}, origin)
        # Route: GET /oauth/start
        elif method == "GET" and path == "/oauth/start":
            response = _handle_oauth_start(parsed["query_params"], parsed["headers"], origin)
        # Route: GET /oauth/callback
        elif method == "GET" and path == "/oauth/callback":
            response = _handle_oauth_callback(parsed["query_params"], parsed["headers"], origin)
        # Route: POST /oauth/name
        elif method == "POST" and path == "/oauth/name":
            response = _handle_oauth_name(parsed["body"], parsed["headers"], origin)
        # Route: POST /auth/token
        elif method == "POST" and path == "/auth/token":
            response = _handle_auth_token(parsed["headers"], origin)
        # Route: GET /
        elif method == "GET" and path == "/":
            response = _handle_dashboard(parsed["headers"], parsed["query_params"], origin)
        # 404 Fallback for unhandled routes
        else:
            response = _make_response(404, {"error": "Not Found", "path": path, "method": method}, origin)
    except Exception as err:
        logger.exception("[API Unhandled Error] %s %s (request_id=%s): %s", method, path, request_id, err)
        response = _make_response(
            500,
            {"error": "Internal Server Error", "request_id": request_id},
            origin,
        )

    duration_ms = round((time.monotonic() - start_time) * 1000, 2)
    _log_response(method, path, response, duration_ms=duration_ms, request_id=request_id)
    return response


if __name__ == "__main__":
    # Local Flask development runner
    from flask import Flask, make_response, request

    app = Flask(__name__)

    @app.route("/", defaults={"path": ""}, methods=["GET", "POST", "OPTIONS"])
    @app.route("/<path:path>", methods=["GET", "POST", "OPTIONS"])
    def local_route(path: str):
        full_path = "/" + path if path else "/"
        raw_headers = {k: v for k, v in request.headers.items()}
        raw_query = {k: v for k, v in request.args.items()}

        mock_event = {
            "rawPath": full_path,
            "queryStringParameters": raw_query,
            "headers": raw_headers,
            "body": request.get_data(as_text=True),
            "isBase64Encoded": False,
            "requestContext": {
                "http": {
                    "method": request.method,
                    "path": full_path,
                    "sourceIp": request.remote_addr or "127.0.0.1",
                }
            },
        }

        res = process_activities(mock_event, None)
        flask_res = make_response(res["body"], res["statusCode"])
        for h_k, h_v in res.get("headers", {}).items():
            flask_res.headers[h_k] = h_v
        return flask_res

    import os
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "").strip().lower() in ("1", "true", "yes")
    print(f"Starting local development server on http://{host}:{port} (debug={debug})...")
    app.run(host=host, port=port, debug=debug)
