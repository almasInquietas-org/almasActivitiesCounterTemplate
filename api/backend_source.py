"""
backend_source.py - AWS Lambda Function URL Entrypoint & Local Dev Server.

Routes:
  - GET  /               -> Dashboard data (JSON)
  - POST /auth/token     -> HMAC-SHA256 handshake for frontend Bearer token
  - GET  /oauth/start    -> Initiate Intervals.icu OAuth flow with CSRF state cookie
  - GET  /oauth/callback -> Intervals.icu OAuth callback & athlete registration (HTML)
  - POST /oauth/name     -> Save athlete display name after OAuth registration (HTML)
  - POST /webhook        -> Ingestion of real-time ACTIVITY_UPLOADED webhooks
"""
import logging
import sys
import time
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
from api import handlers
from api import http_utils
from api import intervals_oauth
from api import rate_limiter
from api import services
from api import templates
from api.http_utils import (
    BadRequestError,
    DASHBOARD_PRIVATE_CACHE_CONTROL,
    DASHBOARD_PUBLIC_CACHE_CONTROL,
    SENSITIVE_HEADERS,
    SENSITIVE_QUERY_PARAMS,
)

http_utils.configure_logging()
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Backward-compatible aliases for existing tests and direct imports
_redact_mapping = http_utils.redact_mapping
_log_request = http_utils.log_request
_log_response = http_utils.log_response
_make_cors_headers = http_utils.make_cors_headers
_make_response = http_utils.make_response
_make_html_response = http_utils.make_html_response
_parse_event = http_utils.parse_event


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
        parsed = http_utils.parse_event(event)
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
        response = http_utils.make_response(400, {"error": str(err)}, origin)
        duration_ms = round((time.monotonic() - start_time) * 1000, 2)
        http_utils.log_response(raw_method, raw_path, response, duration_ms=duration_ms, request_id=request_id, log=logger)
        return response

    method = parsed["method"]
    path = parsed["path"].rstrip("/") or "/"
    parsed["path"] = path

    http_utils.log_request(parsed, request_id=request_id, log=logger)

    origin = parsed["headers"].get("origin")
    client_ip = parsed["client_ip"]

    try:
        if method == "OPTIONS":
            response = {
                "statusCode": 204,
                "headers": http_utils.make_cors_headers(origin),
                "body": "",
            }
        elif method == "POST" and path == "/webhook":
            response = handlers.handle_webhook(parsed["body"], origin)
        elif rate_limiter.is_rate_limited(client_ip):
            response = http_utils.make_response(429, {"error": "Too Many Requests"}, origin)
        elif method == "GET" and path == "/oauth/start":
            response = handlers.handle_oauth_start(parsed["query_params"], parsed["headers"], origin)
        elif method == "GET" and path == "/oauth/callback":
            response = handlers.handle_oauth_callback(parsed["query_params"], parsed["headers"], origin)
        elif method == "POST" and path == "/oauth/name":
            response = handlers.handle_oauth_name(parsed["body"], parsed["headers"], origin)
        elif method == "POST" and path == "/auth/token":
            response = handlers.handle_auth_token(parsed["headers"], origin)
        elif method == "GET" and path == "/":
            response = handlers.handle_dashboard(parsed["headers"], parsed["query_params"], origin)
        else:
            response = http_utils.make_response(404, {"error": "Not Found", "path": path, "method": method}, origin)
    except Exception as err:
        logger.exception("[API Unhandled Error] %s %s (request_id=%s): %s", method, path, request_id, err)
        response = http_utils.make_response(
            500,
            {"error": "Internal Server Error", "request_id": request_id},
            origin,
        )

    duration_ms = round((time.monotonic() - start_time) * 1000, 2)
    http_utils.log_response(method, path, response, duration_ms=duration_ms, request_id=request_id, log=logger)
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
