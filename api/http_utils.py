"""
http_utils.py - Lambda Function URL event parsing, CORS, response builders, and redacted logging.
"""
import base64
import binascii
from http.cookies import SimpleCookie
import json
import logging
from typing import Any
import urllib.parse

from api import api_config as config
from api.utils import DecimalEncoder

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

DASHBOARD_PUBLIC_CACHE_CONTROL = "public, max-age=30, stale-while-revalidate=60"
DASHBOARD_PRIVATE_CACHE_CONTROL = "private, max-age=30"


class BadRequestError(Exception):
    """Exception raised when an incoming Lambda event payload cannot be parsed."""
    pass


def configure_logging() -> None:
    """Configure root logger so AWS Lambda CloudWatch captures INFO+ logs."""
    root_logger = logging.getLogger()
    if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
        root_logger.setLevel(logging.INFO)
    if not root_logger.handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )


def redact_mapping(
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


def log_request(
    parsed: dict[str, Any],
    request_id: str = "",
    *,
    log: logging.Logger | None = None,
) -> None:
    """Log incoming HTTP request metadata with sensitive headers and query parameters redacted."""
    active_logger = log or logger
    body_length = len(parsed.get("body") or "")
    active_logger.info(
        "[API Request] %s %s | request_id=%s | client_ip=%s | query_params=%s | headers=%s | body_length=%d",
        parsed.get("method"),
        parsed.get("path"),
        request_id,
        parsed.get("client_ip"),
        json.dumps(redact_mapping(parsed.get("query_params"), SENSITIVE_QUERY_PARAMS)),
        json.dumps(redact_mapping(parsed.get("headers"), SENSITIVE_HEADERS)),
        body_length,
    )


def log_response(
    method: str,
    path: str,
    response: dict[str, Any],
    duration_ms: float | None = None,
    request_id: str = "",
    *,
    log: logging.Logger | None = None,
) -> None:
    """Log outgoing HTTP response metadata without exposing response bodies."""
    active_logger = log or logger
    status_code = response.get("statusCode")
    headers = response.get("headers") or {}
    body_length = len(str(response.get("body") or ""))
    content_type = str(headers.get("Content-Type") or headers.get("content-type") or "")
    redacted_headers = redact_mapping(headers, SENSITIVE_HEADERS)
    duration_str = f"{duration_ms:.2f}" if duration_ms is not None else "n/a"

    log_fn = active_logger.warning if (status_code and int(status_code) >= 400) else active_logger.info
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


def make_cors_headers(origin: str | None = None) -> dict[str, str]:
    """Generate CORS headers based on request origin and config, failing closed when restricted."""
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


def make_response(
    status_code: int,
    body_dict: dict[str, Any],
    origin: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Create a standardized JSON Lambda Function URL response."""
    headers = {
        "Content-Type": "application/json",
        **make_cors_headers(origin),
    }
    if extra_headers:
        headers.update(extra_headers)
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(body_dict, cls=DecimalEncoder),
    }


def make_html_response(
    status_code: int,
    html_body: str,
    origin: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Create a standardized HTML Lambda Function URL response."""
    headers = {
        "Content-Type": "text/html; charset=utf-8",
        **make_cors_headers(origin),
    }
    if extra_headers:
        headers.update(extra_headers)
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": html_body,
    }


def parse_cookies(cookie_header: str) -> dict[str, str]:
    """Parse an HTTP Cookie header into a name -> value dictionary."""
    if not cookie_header:
        return {}
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header)
    except Exception:
        return {}
    return {name: morsel.value for name, morsel in cookie.items()}


def is_https_request(headers: dict[str, str]) -> bool:
    """Return True when the request arrived over HTTPS (defaulting True outside localhost)."""
    proto = str(headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto:
        return proto == "https"
    host = str(headers.get("host") or "").split(":")[0].strip().lower()
    return host not in ("localhost", "127.0.0.1", "::1", "[::1]")


def parse_event(event: dict[str, Any]) -> dict[str, Any]:
    """
    Extract method, path, query parameters, headers, client IP, and decoded body
    from both Lambda Function URL v1.0 and v2.0 payloads.
    """
    request_ctx = event.get("requestContext") or {}
    http_ctx = request_ctx.get("http") or {}

    method = http_ctx.get("method") or event.get("httpMethod") or "GET"
    method = method.upper()

    path = event.get("rawPath") or event.get("path") or "/"
    query_params = event.get("queryStringParameters") or {}

    raw_headers = event.get("headers") or {}
    headers = {str(k).lower(): ("" if v is None else str(v)) for k, v in raw_headers.items()}

    client_ip = (
        http_ctx.get("sourceIp")
        or request_ctx.get("identity", {}).get("sourceIp")
        or "0.0.0.0"
    )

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


def parse_form_or_json_body(body_str: str, headers: dict[str, str]) -> dict[str, str]:
    """Parse a POST body from application/x-www-form-urlencoded or application/json."""
    content_type = str(headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        data = json.loads(body_str or "{}")
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return {str(k): str(v) if v is not None else "" for k, v in data.items()}

    parsed_qs = urllib.parse.parse_qs(body_str or "", keep_blank_values=True)
    return {k: vals[0] if vals else "" for k, vals in parsed_qs.items()}
