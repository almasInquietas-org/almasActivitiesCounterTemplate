"""
Unit tests for api/http_utils.py event parsing, CORS, response builders, and log redaction.
"""
import base64
from decimal import Decimal
import json
import logging

import pytest

from api import api_config as config
from api import http_utils


def test_redact_mapping_case_insensitive_and_non_mutating():
    original = {
        "Authorization": "Bearer secret",
        "X-Api-Key": "key-123",
        "Host": "api.example.com",
    }
    redacted = http_utils.redact_mapping(original, http_utils.SENSITIVE_HEADERS)
    assert redacted == {
        "Authorization": "[REDACTED]",
        "X-Api-Key": "[REDACTED]",
        "Host": "api.example.com",
    }
    assert original["Authorization"] == "Bearer secret"
    assert http_utils.redact_mapping(None, http_utils.SENSITIVE_HEADERS) == {}


def test_parse_cookies_and_is_https_request():
    assert http_utils.parse_cookies("") == {}
    assert http_utils.parse_cookies("oauth_state=abc123; theme=teal") == {
        "oauth_state": "abc123",
        "theme": "teal",
    }
    assert http_utils.parse_cookies("malformed;;;") == {}

    assert http_utils.is_https_request({"x-forwarded-proto": "https, http"}) is True
    assert http_utils.is_https_request({"x-forwarded-proto": "http"}) is False
    assert http_utils.is_https_request({"host": "localhost:5000"}) is False
    assert http_utils.is_https_request({"host": "127.0.0.1:5000"}) is False
    assert http_utils.is_https_request({"host": "api.example.com"}) is True


def test_parse_event_v1_v2_and_base64_errors():
    v1 = {
        "httpMethod": "post",
        "path": "/webhook",
        "queryStringParameters": {"a": "1"},
        "headers": {"X-None": None, "Host": "example.com"},
        "body": '{"ok":true}',
        "isBase64Encoded": False,
        "requestContext": {"identity": {"sourceIp": "192.0.2.1"}},
    }
    parsed_v1 = http_utils.parse_event(v1)
    assert parsed_v1["method"] == "POST"
    assert parsed_v1["path"] == "/webhook"
    assert parsed_v1["headers"] == {"x-none": "", "host": "example.com"}
    assert parsed_v1["client_ip"] == "192.0.2.1"
    assert parsed_v1["body"] == '{"ok":true}'

    encoded = base64.b64encode(b"payload").decode("ascii")
    v2 = {
        "rawPath": "/auth/token",
        "headers": {},
        "body": encoded,
        "isBase64Encoded": True,
        "requestContext": {"http": {"method": "POST", "sourceIp": "198.51.100.2"}},
    }
    parsed_v2 = http_utils.parse_event(v2)
    assert parsed_v2["body"] == "payload"
    assert parsed_v2["client_ip"] == "198.51.100.2"

    assert http_utils.parse_event({"isBase64Encoded": True, "body": ""})["body"] == ""

    with pytest.raises(http_utils.BadRequestError):
        http_utils.parse_event({"isBase64Encoded": True, "body": "not!valid!base64"})


def test_parse_form_or_json_body():
    assert http_utils.parse_form_or_json_body(
        "athlete_id=i1&name=Daniel+F",
        {"content-type": "application/x-www-form-urlencoded"},
    ) == {"athlete_id": "i1", "name": "Daniel F"}

    assert http_utils.parse_form_or_json_body(
        '{"athlete_id": "i1", "name": null}',
        {"content-type": "application/json; charset=utf-8"},
    ) == {"athlete_id": "i1", "name": ""}

    with pytest.raises(ValueError):
        http_utils.parse_form_or_json_body('["not-a-dict"]', {"content-type": "application/json"})

    with pytest.raises(json.JSONDecodeError):
        http_utils.parse_form_or_json_body("{bad", {"content-type": "application/json"})


def test_response_builders_and_redacted_logging(monkeypatch, caplog):
    monkeypatch.setattr(config, "CORS_ALLOWED_ORIGINS", ["https://app.example.com"])

    json_resp = http_utils.make_response(
        200,
        {"total_km": Decimal("12.50")},
        origin="https://app.example.com",
        extra_headers={"Cache-Control": "no-store"},
    )
    assert json_resp["statusCode"] == 200
    assert json_resp["headers"]["Access-Control-Allow-Origin"] == "https://app.example.com"
    assert json_resp["headers"]["Vary"] == "Origin"
    assert json_resp["headers"]["Cache-Control"] == "no-store"
    assert json.loads(json_resp["body"]) == {"total_km": 12.5}

    html_resp = http_utils.make_html_response(400, "<p>err</p>", origin="https://evil.example.com")
    assert html_resp["headers"]["Content-Type"] == "text/html; charset=utf-8"
    assert "Access-Control-Allow-Origin" not in html_resp["headers"]

    with caplog.at_level(logging.INFO):
        http_utils.log_request(
            {
                "method": "GET",
                "path": "/oauth/callback",
                "client_ip": "1.2.3.4",
                "query_params": {"code": "secret-code", "club": "almas"},
                "headers": {"authorization": "Bearer top-secret", "host": "api.example.com"},
                "body": "raw-secret-body",
            },
            request_id="req-1",
        )
        http_utils.log_response(
            "GET",
            "/oauth/callback",
            {
                "statusCode": 401,
                "headers": {"Content-Type": "application/json", "Set-Cookie": "oauth_state=nonce"},
                "body": "response-secret-body",
            },
            duration_ms=12.345,
            request_id="req-1",
        )

    assert "secret-code" not in caplog.text
    assert "top-secret" not in caplog.text
    assert "raw-secret-body" not in caplog.text
    assert "oauth_state=nonce" not in caplog.text
    assert "response-secret-body" not in caplog.text
    assert "[REDACTED]" in caplog.text
    assert "duration_ms=12.35" in caplog.text
