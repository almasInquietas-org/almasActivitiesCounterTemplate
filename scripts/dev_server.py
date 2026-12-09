"""
scripts/dev_server.py - Local Flask development server wrapping the AWS Lambda entrypoint.

Usage:
    python scripts/dev_server.py
"""
from collections.abc import Mapping
import os
from pathlib import Path
import sys

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def resolve_server_config(env: Mapping[str, str] | None = None) -> tuple[str, int, bool]:
    """Return (host, port, debug) for the local Flask server from environment variables."""
    source = os.environ if env is None else env
    host = source.get("FLASK_HOST", "127.0.0.1")
    port = int(source.get("PORT", "5000"))
    debug = source.get("FLASK_DEBUG", "").strip().lower() in ("1", "true", "yes")
    return host, port, debug


def create_app():
    """Create and configure the Flask app forwarding HTTP requests to process_activities."""
    from flask import Flask, make_response, request
    from api.backend_source import process_activities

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

    return app


def main() -> None:
    """Start the local Flask development server."""
    host, port, debug = resolve_server_config()
    app = create_app()
    print(f"Starting local development server on http://{host}:{port} (debug={debug})...")
    app.run(host=host, port=port, debug=debug)


if __name__ == "__main__":
    main()
