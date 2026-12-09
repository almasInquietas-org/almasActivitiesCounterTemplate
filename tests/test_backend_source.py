import base64
import json
from unittest.mock import patch
from api import api_config as config
from api.intervals_oauth import OAuthError


def make_v1_event(http_method="GET", path="/", query_params=None, headers=None, body=None, source_ip="127.0.0.1", is_base64=False):
    return {
        "httpMethod": http_method,
        "path": path,
        "queryStringParameters": query_params or {},
        "headers": headers or {},
        "body": body or "",
        "isBase64Encoded": is_base64,
        "requestContext": {
            "identity": {
                "sourceIp": source_ip
            }
        }
    }


def make_v2_event(method="GET", raw_path="/", query_params=None, headers=None, body=None, source_ip="127.0.0.1", is_base64=False):
    return {
        "rawPath": raw_path,
        "queryStringParameters": query_params or {},
        "headers": headers or {},
        "body": body or "",
        "isBase64Encoded": is_base64,
        "requestContext": {
            "http": {
                "method": method,
                "path": raw_path,
                "sourceIp": source_ip
            }
        }
    }


def make_oauth_state_and_cookie(club_id: str = "default") -> tuple[str, str]:
    from api.intervals_oauth import generate_oauth_state

    state_token, nonce = generate_oauth_state(club_id)
    return state_token, f"oauth_state={nonce}"


def test_parse_event_v1():
    from api.backend_source import _parse_event
    event = make_v1_event(
        http_method="GET",
        path="/oauth/callback",
        query_params={"code": "auth123", "state": "club_test"},
        headers={"Host": "api.example.com", "X-Custom": "val"},
        source_ip="192.168.1.10",
    )
    parsed = _parse_event(event)
    assert parsed["method"] == "GET"
    assert parsed["path"] == "/oauth/callback"
    assert parsed["query_params"] == {"code": "auth123", "state": "club_test"}
    assert parsed["headers"]["host"] == "api.example.com"
    assert parsed["headers"]["x-custom"] == "val"
    assert parsed["client_ip"] == "192.168.1.10"
    assert parsed["body"] == ""


def test_parse_event_v2_and_base64():
    from api.backend_source import _parse_event
    encoded_body = base64.b64encode(b"hello world").decode("utf-8")
    event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        query_params={"test": "1"},
        headers={"Content-Type": "application/json"},
        body=encoded_body,
        source_ip="10.0.0.5",
        is_base64=True,
    )
    parsed = _parse_event(event)
    assert parsed["method"] == "POST"
    assert parsed["path"] == "/webhook"
    assert parsed["query_params"] == {"test": "1"}
    assert parsed["headers"]["content-type"] == "application/json"
    assert parsed["client_ip"] == "10.0.0.5"
    assert parsed["body"] == "hello world"


def test_oauth_callback_success(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api.db import get_athlete

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    state_token, cookie_hdr = make_oauth_state_and_cookie("test_club")

    event = make_v2_event(
        method="GET",
        raw_path="/oauth/callback",
        query_params={"code": "mock_code_123", "state": state_token},
        headers={"Cookie": cookie_hdr},
    )

    with patch("api.backend_source.intervals_oauth.exchange_code_for_token") as mock_exchange:
        mock_exchange.return_value = {
            "access_token": "token_abc_xyz",
            "athlete_id": "i99999",
            "intervals_username": "test_icu_handle"
        }
        response = process_activities(event, None)

    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"] == "text/html; charset=utf-8"
    assert "Max-Age=0" in response["headers"].get("Set-Cookie", "")
    assert "Registration Successful" in response["body"]
    assert "test_icu_handle" in response["body"]
    assert "test_club" in response["body"]
    assert '<form method="POST" action="/oauth/name"' in response["body"]

    # Verify athlete was saved in DynamoDB without plaintext access_token
    athlete = get_athlete("i99999")
    assert athlete is not None
    assert athlete["athlete_id"] == "i99999"
    assert athlete["intervals_username"] == "test_icu_handle"
    assert athlete["name"] == ""
    assert "access_token" not in athlete
    assert athlete["clubs"] == ["test_club"]


def test_oauth_callback_default_club(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api.db import get_athlete

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    state_token, cookie_hdr = make_oauth_state_and_cookie("default")

    event = make_v1_event(
        http_method="GET",
        path="/oauth/callback",
        query_params={"code": "mock_code_456", "state": state_token},
        headers={"Cookie": cookie_hdr},
    )

    with patch("api.backend_source.intervals_oauth.exchange_code_for_token") as mock_exchange:
        mock_exchange.return_value = {
            "access_token": "token_default_club",
            "athlete_id": "i88888",
            "intervals_username": "default_runner_handle"
        }
        response = process_activities(event, None)

    assert response["statusCode"] == 200
    assert "Registration Successful" in response["body"]
    assert "default_runner_handle" in response["body"]
    assert "default" in response["body"]
    assert 'action="/oauth/name"' in response["body"]

    athlete = get_athlete("i88888")
    assert athlete is not None
    assert athlete["intervals_username"] == "default_runner_handle"
    assert athlete["name"] == ""
    assert "access_token" not in athlete
    assert athlete["clubs"] == ["default"]


def test_oauth_callback_missing_code():
    from api.backend_source import process_activities

    event = make_v2_event(
        method="GET",
        raw_path="/oauth/callback",
        query_params={"state": "some_club"}
    )
    response = process_activities(event, None)
    assert response["statusCode"] == 400
    assert response["headers"]["Content-Type"] == "text/html; charset=utf-8"
    assert "Could Not Connect" in response["body"] or "Registration Failed" in response["body"]
    assert "Missing authorization code" in response["body"]


def test_oauth_callback_access_denied():
    from api.backend_source import process_activities

    event = make_v2_event(
        method="GET",
        raw_path="/oauth/callback",
        query_params={"error": "access_denied", "state": "some_club"}
    )
    response = process_activities(event, None)
    assert response["statusCode"] == 400
    assert response["headers"]["Content-Type"] == "text/html; charset=utf-8"
    assert "Access was denied" in response["body"]


def test_oauth_callback_token_exchange_error(monkeypatch):
    from api.backend_source import process_activities

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    state_token, cookie_hdr = make_oauth_state_and_cookie("some_club")

    event = make_v2_event(
        method="GET",
        raw_path="/oauth/callback",
        query_params={"code": "bad_code", "state": state_token},
        headers={"Cookie": cookie_hdr},
    )

    with patch("api.backend_source.intervals_oauth.exchange_code_for_token") as mock_exchange:
        mock_exchange.side_effect = OAuthError("Upstream Intervals.icu 400 Bad Request")
        response = process_activities(event, None)

    assert response["statusCode"] == 400
    assert response["headers"]["Content-Type"] == "text/html; charset=utf-8"
    assert "Registration Failed" in response["body"] or "Could Not Connect" in response["body"]
    assert "Upstream Intervals.icu 400 Bad Request" in response["body"]


# --- POST /oauth/name Tests ---

def test_oauth_name_form_submission_base64_success(dynamodb_mock, monkeypatch):
    import urllib.parse
    from api.backend_source import process_activities
    from api.db import get_athlete, save_athlete
    from api.intervals_oauth import generate_name_token

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    save_athlete("i99999", "icu_unique_handle", "test_club")
    token = generate_name_token("i99999")

    form_body = urllib.parse.urlencode({
        "athlete_id": "i99999",
        "club_id": "test_club",
        "token": token,
        "name": "Daniel Fernández",
    })
    encoded_body = base64.b64encode(form_body.encode("utf-8")).decode("utf-8")

    event = make_v2_event(
        method="POST",
        raw_path="/oauth/name",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body=encoded_body,
        is_base64=True,
    )
    response = process_activities(event, None)

    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"] == "text/html; charset=utf-8"
    assert "Daniel Fernández" in response["body"]
    assert "<form" not in response["body"]

    athlete = get_athlete("i99999")
    assert athlete["intervals_username"] == "icu_unique_handle"
    assert athlete["name"] == "Daniel Fernández"


def test_oauth_name_json_submission_success(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api.db import get_athlete, save_athlete
    from api.intervals_oauth import generate_name_token

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    save_athlete("i88888", "icu_json_handle", "club_json")
    token = generate_name_token("i88888")

    event = make_v2_event(
        method="POST",
        raw_path="/oauth/name",
        headers={"Content-Type": "application/json"},
        body=json.dumps({
            "athlete_id": "i88888",
            "club_id": "club_json",
            "token": token,
            "name": "Lucía Martínez",
        }),
    )
    response = process_activities(event, None)

    assert response["statusCode"] == 200
    assert "Lucía Martínez" in response["body"]
    athlete = get_athlete("i88888")
    assert athlete["intervals_username"] == "icu_json_handle"
    assert athlete["name"] == "Lucía Martínez"


def test_oauth_name_empty_or_too_long_returns_400_with_form(dynamodb_mock, monkeypatch):
    import urllib.parse
    from api.backend_source import process_activities
    from api.db import save_athlete
    from api.intervals_oauth import generate_name_token

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    save_athlete("i77777", "icu_handle", "club_a")
    token = generate_name_token("i77777")

    for bad_name in ["   ", "A" * 81]:
        form_body = urllib.parse.urlencode({
            "athlete_id": "i77777",
            "club_id": "club_a",
            "token": token,
            "name": bad_name,
        })
        event = make_v2_event(
            method="POST",
            raw_path="/oauth/name",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=form_body,
        )
        response = process_activities(event, None)
        assert response["statusCode"] == 400
        assert '<form method="POST" action="/oauth/name"' in response["body"]
        assert "1 to 80 characters" in response["body"]


def test_oauth_name_invalid_or_expired_token_returns_403(dynamodb_mock, monkeypatch):
    import urllib.parse
    from api.backend_source import process_activities
    from api.db import get_athlete, save_athlete
    from api.intervals_oauth import generate_name_token

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    save_athlete("i66666", "icu_handle", "club_a")

    for bad_token in ["invalid.token", generate_name_token("i66666", ttl_seconds=-5)]:
        form_body = urllib.parse.urlencode({
            "athlete_id": "i66666",
            "club_id": "club_a",
            "token": bad_token,
            "name": "Hacker",
        })
        event = make_v2_event(
            method="POST",
            raw_path="/oauth/name",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=form_body,
        )
        response = process_activities(event, None)
        assert response["statusCode"] == 403
        assert get_athlete("i66666")["name"] == ""


# --- Story 6: POST /webhook & Flow Tests ---

def test_webhook_invalid_secret(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "super-secret-123")

    payload = {
        "secret": "wrong-secret",
        "events": []
    }
    event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        body=json.dumps(payload),
    )
    response = process_activities(event, None)
    assert response["statusCode"] == 401
    data = json.loads(response["body"])
    assert data.get("error") == "Unauthorized"


def test_webhook_empty_secret_unauthorized(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    # If INTERVALS_WEBHOOK_SECRET is empty string or unset, all requests should be 401
    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "")

    payload = {
        "secret": "",
        "events": []
    }
    event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        body=json.dumps(payload),
    )
    response = process_activities(event, None)
    assert response["statusCode"] == 401


def test_webhook_malformed_json():
    from api.backend_source import process_activities

    event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        body="not-a-valid-json{{{",
    )
    response = process_activities(event, None)
    assert response["statusCode"] == 400
    data = json.loads(response["body"])
    assert "Malformed JSON" in data.get("error", "")


def test_webhook_valid_ingestion(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api.db import save_athlete, get_all_activities
    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "test-secret")

    # Pre-register athlete with intervals_username and custom name
    save_athlete("i2049151", "dani_icu_handle", "almas_inquietas", name="Daniel Fernandez")

    payload = {
        "secret": "test-secret",
        "events": [
            {
                "athlete_id": "i2049151",
                "type": "ACTIVITY_UPLOADED",
                "timestamp": "2026-10-24T06:40:47.011+00:00",
                "activity": {
                    "id": 48566307,
                    "start_date_local": "2026-10-24T06:30:00",
                    "type": "Ride",
                    "name": "Morning Ride",
                    "moving_time": 3600,
                    "distance": 30000,
                    "total_elevation_gain": 250
                }
            }
        ]
    }

    event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        body=json.dumps(payload),
    )
    response = process_activities(event, None)
    assert response["statusCode"] == 200
    data = json.loads(response["body"])
    assert data["status"] == "ok"
    assert data["processed"] == 1
    assert data["saved"] == 1

    # Verify activity stored in DynamoDB
    activities = get_all_activities()
    assert len(activities) == 1
    act = activities[0]
    assert act["activity_id"] == "48566307"
    assert act["athlete_id"] == "i2049151"
    assert act["athlete"] == "Daniel Fernandez"
    assert act["clubs"] == ["almas_inquietas"]
    assert float(act["distance_km"]) == 30.0


def test_webhook_idempotency_duplicate_activity(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api.db import save_athlete, get_all_activities
    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "test-secret")

    save_athlete("i2049151", "dani_icu", "almas_inquietas", name="Daniel Fernandez")

    payload = {
        "secret": "test-secret",
        "events": [
            {
                "athlete_id": "i2049151",
                "type": "ACTIVITY_UPLOADED",
                "activity": {
                    "id": 48566307,
                    "distance": 10000,
                    "name": "Run",
                    "type": "Run",
                }
            }
        ]
    }
    event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        body=json.dumps(payload),
    )

    # First attempt: processed=1, saved=1
    res1 = process_activities(event, None)
    assert res1["statusCode"] == 200
    data1 = json.loads(res1["body"])
    assert data1["processed"] == 1
    assert data1["saved"] == 1

    # Second attempt: processed=1, saved=0 (idempotent, ConditionalCheckFailedException caught)
    res2 = process_activities(event, None)
    assert res2["statusCode"] == 200
    data2 = json.loads(res2["body"])
    assert data2["processed"] == 1
    assert data2["saved"] == 0

    assert len(get_all_activities()) == 1


def test_webhook_unknown_athlete_and_non_activity_event(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api.db import save_athlete, get_all_activities
    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "test-secret")

    save_athlete("i100", "known_handle", "club1", name="Known Athlete")

    payload = {
        "secret": "test-secret",
        "events": [
            # 1. Non-ACTIVITY_UPLOADED event (e.g. ATHLETE_UPDATED) -> ignored
            {
                "athlete_id": "i100",
                "type": "ATHLETE_UPDATED",
                "activity": {"id": 111}
            },
            # 2. Unknown athlete -> skipped gracefully
            {
                "athlete_id": "i_unknown_999",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": 222, "name": "Secret Run", "distance": 5000}
            },
            # 3. Known athlete -> processed & saved
            {
                "athlete_id": "i100",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": 333, "name": "Known Run", "distance": 5000}
            }
        ]
    }

    event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        body=json.dumps(payload),
    )
    response = process_activities(event, None)
    assert response["statusCode"] == 200
    data = json.loads(response["body"])
    assert data["processed"] == 2  # Only the 2 ACTIVITY_UPLOADED events counted in processed
    assert data["saved"] == 1      # Only the known athlete saved

    activities = get_all_activities()
    assert len(activities) == 1
    assert activities[0]["activity_id"] == "333"


def test_e2e_flow_callback_webhook_and_dashboard(dynamodb_mock, monkeypatch):
    """
    E2E flow test:
    1. OAuth callback registers athlete with intervals_username in club 'ciclistas_valencia'
    2. Athlete submits custom display name via POST /oauth/name
    3. Webhook arrives with a 45.5 km ride for athlete
    4. GET / returns dashboard data reflecting the athlete-provided name (not intervals_username)
    """
    import re
    import urllib.parse
    from api.backend_source import process_activities
    from api.db import get_athlete

    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "webhook-sec")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    # Passthrough auth for GET / to verify dashboard aggregation
    monkeypatch.setattr(config, "API_KEY", "")
    monkeypatch.setattr(config, "API_SIGNING_SECRET", "")

    # Step 1: OAuth Callback
    state_token, cookie_hdr = make_oauth_state_and_cookie("ciclistas_valencia")
    cb_event = make_v2_event(
        method="GET",
        raw_path="/oauth/callback",
        query_params={"code": "auth_code_789", "state": state_token},
        headers={"Cookie": cookie_hdr},
    )
    with patch("api.backend_source.intervals_oauth.exchange_code_for_token") as mock_exchange:
        mock_exchange.return_value = {
            "access_token": "token_valencia",
            "athlete_id": "i777",
            "intervals_username": "dani_valencia_99"
        }
        cb_res = process_activities(cb_event, None)
    assert cb_res["statusCode"] == 200
    assert 'action="/oauth/name"' in cb_res["body"]

    # Extract signed token rendered in the HTML form
    token_match = re.search(r'name="token"\s+value="([^"]+)"', cb_res["body"])
    assert token_match is not None
    form_token = token_match.group(1)

    # Step 2: Athlete submits custom display name
    name_event = make_v2_event(
        method="POST",
        raw_path="/oauth/name",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body=urllib.parse.urlencode({
            "athlete_id": "i777",
            "club_id": "ciclistas_valencia",
            "token": form_token,
            "name": "Daniel F.",
        }),
    )
    name_res = process_activities(name_event, None)
    assert name_res["statusCode"] == 200
    assert "Daniel F." in name_res["body"]

    saved = get_athlete("i777")
    assert saved["intervals_username"] == "dani_valencia_99"
    assert saved["name"] == "Daniel F."

    # Step 3: Webhook receiver
    webhook_event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        body=json.dumps({
            "secret": "webhook-sec",
            "events": [
                {
                    "athlete_id": "i777",
                    "type": "ACTIVITY_UPLOADED",
                    "activity": {
                        "id": 998877,
                        "name": "Gran Fondo",
                        "type": "Ride",
                        "distance": 45500,
                        "start_date_local": "2026-10-25T08:00:00"
                    }
                }
            ]
        })
    )
    wh_res = process_activities(webhook_event, None)
    assert wh_res["statusCode"] == 200
    wh_data = json.loads(wh_res["body"])
    assert wh_data["processed"] == 1
    assert wh_data["saved"] == 1

    # Step 4: GET / (Dashboard route)
    dash_event = make_v2_event(method="GET", raw_path="/")
    dash_res = process_activities(dash_event, None)
    assert dash_res["statusCode"] == 200
    dash_data = json.loads(dash_res["body"])
    assert dash_data["total_km"] == 45.5
    assert dash_data["total_activities"] == 1
    assert len(dash_data["top_athletes"]) == 1
    assert dash_data["top_athletes"][0]["athlete_name"] == "Daniel F."
    assert dash_data["last_activities"][0]["athlete"] == "Daniel F."
    assert dash_data["top_athletes"][0]["currentKm"] == 45.5


def test_e2e_flow_fallback_to_intervals_username_when_name_skipped(dynamodb_mock, monkeypatch):
    """If an athlete does not submit the name form, webhook falls back to intervals_username."""
    from api.backend_source import process_activities
    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "webhook-sec")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    monkeypatch.setattr(config, "API_KEY", "")
    monkeypatch.setattr(config, "API_SIGNING_SECRET", "")

    state_token, cookie_hdr = make_oauth_state_and_cookie("ciclistas_valencia")
    cb_event = make_v2_event(
        method="GET",
        raw_path="/oauth/callback",
        query_params={"code": "auth_code_skip", "state": state_token},
        headers={"Cookie": cookie_hdr},
    )
    with patch("api.backend_source.intervals_oauth.exchange_code_for_token") as mock_exchange:
        mock_exchange.return_value = {
            "access_token": "token_skip",
            "athlete_id": "i778",
            "intervals_username": "fallback_handle"
        }
        assert process_activities(cb_event, None)["statusCode"] == 200

    wh_event = make_v2_event(
        method="POST",
        raw_path="/webhook",
        body=json.dumps({
            "secret": "webhook-sec",
            "events": [{
                "athlete_id": "i778",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": 112233, "name": "Run", "type": "Run", "distance": 10000, "start_date_local": "2026-10-26T08:00:00"}
            }]
        })
    )
    assert process_activities(wh_event, None)["statusCode"] == 200

    dash_data = json.loads(process_activities(make_v2_event(method="GET", raw_path="/"), None)["body"])
    assert dash_data["top_athletes"][0]["athlete_name"] == "fallback_handle"


def test_options_cors_preflight():
    from api.backend_source import process_activities
    event = make_v2_event(method="OPTIONS", raw_path="/")
    res = process_activities(event, None)
    assert res["statusCode"] == 204
    assert res["headers"]["Access-Control-Allow-Methods"] == "GET,POST,OPTIONS"


def test_auth_token_and_protected_dashboard(dynamodb_mock, monkeypatch):
    import time
    import hmac
    import hashlib
    from api.backend_source import process_activities
    from api import api_config as cfg

    monkeypatch.setattr(cfg, "API_KEY", "secret-api-key")
    monkeypatch.setattr(cfg, "API_SIGNING_SECRET", "secret-signing-key")
    monkeypatch.setattr(cfg, "AUTH_TOLERANCE_SECONDS", 300)
    monkeypatch.setattr(cfg, "TOKEN_TTL_SECONDS", 300)

    # 1. Invalid signature on /auth/token
    bad_auth_event = make_v2_event(
        method="POST",
        raw_path="/auth/token",
        headers={"x-api-key": "secret-api-key", "x-signature": "wrong"}
    )
    res_bad = process_activities(bad_auth_event, None)
    assert res_bad["statusCode"] == 401

    # 2. Valid signature on /auth/token
    now_ts = str(time.time())
    nonce = "test-nonce-123"
    msg = f"{now_ts}.{nonce}".encode("utf-8")
    valid_sig = hmac.new(b"secret-signing-key", msg, hashlib.sha256).hexdigest()

    good_auth_event = make_v2_event(
        method="POST",
        raw_path="/auth/token",
        headers={
            "x-api-key": "secret-api-key",
            "x-timestamp": now_ts,
            "x-nonce": nonce,
            "x-signature": valid_sig,
        }
    )
    res_token = process_activities(good_auth_event, None)
    assert res_token["statusCode"] == 200
    token_body = json.loads(res_token["body"])
    token = token_body["token"]

    # 3. Request GET / without token -> 401
    unauth_dash = make_v2_event(method="GET", raw_path="/")
    res_unauth = process_activities(unauth_dash, None)
    assert res_unauth["statusCode"] == 401

    # 4. Request GET / with valid Bearer token -> 200
    auth_dash = make_v2_event(
        method="GET",
        raw_path="/",
        headers={"authorization": f"Bearer {token}"}
    )
    res_auth = process_activities(auth_dash, None)
    assert res_auth["statusCode"] == 200


def test_rate_limiting_route(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api import api_config as cfg

    monkeypatch.setattr(cfg, "RATE_LIMIT_MAX", 2)
    monkeypatch.setattr(cfg, "RATE_LIMIT_WINDOW", 60)

    event = make_v2_event(method="GET", raw_path="/", source_ip="203.0.113.1")
    assert process_activities(event, None)["statusCode"] == 200
    assert process_activities(event, None)["statusCode"] == 200
    assert process_activities(event, None)["statusCode"] == 429


def test_not_found_route():
    from api.backend_source import process_activities
    event = make_v2_event(method="GET", raw_path="/nonexistent")
    res = process_activities(event, None)
    assert res["statusCode"] == 404


def test_request_and_response_logging(caplog):
    import logging
    from api.backend_source import process_activities

    with caplog.at_level(logging.INFO):
        event = make_v2_event(
            method="GET",
            raw_path="/oauth/callback",
            query_params={"state": "almas"},
        )
        res = process_activities(event, None)

    assert res["statusCode"] == 400
    assert any("[API Request] GET /oauth/callback" in rec.message for rec in caplog.records)
    assert any("[API Response] GET /oauth/callback -> status=400" in rec.message for rec in caplog.records)


def test_logs_redact_secrets_and_omit_bodies(dynamodb_mock, monkeypatch, caplog):
    import hashlib
    import hmac
    import logging
    import re
    import time
    import urllib.parse
    from api.backend_source import process_activities

    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "sentinel-webhook-secret-999")
    monkeypatch.setattr(config, "API_KEY", "sentinel-api-key-999")
    monkeypatch.setattr(config, "API_SIGNING_SECRET", "sentinel-signing-secret-999")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "sentinel-oauth-client-secret-999")
    monkeypatch.setattr(config, "AUTH_TOLERANCE_SECONDS", 300)
    monkeypatch.setattr(config, "TOKEN_TTL_SECONDS", 300)

    state_token, cookie_hdr = make_oauth_state_and_cookie("club_redact")
    with caplog.at_level(logging.INFO):
        # 1. GET /oauth/callback
        cb_event = make_v2_event(
            method="GET",
            raw_path="/oauth/callback",
            query_params={"code": "sentinel-oauth-code-999", "state": state_token},
            headers={"Cookie": cookie_hdr},
        )
        with patch("api.backend_source.intervals_oauth.exchange_code_for_token") as mock_exchange:
            mock_exchange.return_value = {
                "access_token": "sentinel-access-token-999",
                "athlete_id": "i_redact_1",
                "intervals_username": "redact_handle",
            }
            cb_res = process_activities(cb_event, None)
        assert cb_res["statusCode"] == 200
        token_match = re.search(r'name="token"\s+value="([^"]+)"', cb_res["body"])
        assert token_match is not None
        form_token = token_match.group(1)

        # 2. POST /oauth/name
        name_res = process_activities(
            make_v2_event(
                method="POST",
                raw_path="/oauth/name",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                body=urllib.parse.urlencode({
                    "athlete_id": "i_redact_1",
                    "club_id": "club_redact",
                    "token": form_token,
                    "name": "Redacted Runner",
                }),
            ),
            None,
        )
        assert name_res["statusCode"] == 200

        # 3. POST /webhook
        wh_res = process_activities(
            make_v2_event(
                method="POST",
                raw_path="/webhook",
                body=json.dumps({
                    "secret": "sentinel-webhook-secret-999",
                    "events": [{
                        "athlete_id": "i_redact_1",
                        "type": "ACTIVITY_UPLOADED",
                        "activity": {"id": 987654, "name": "Secret Run", "type": "Run", "distance": 5000},
                    }],
                }),
            ),
            None,
        )
        assert wh_res["statusCode"] == 200

        # 4. POST /auth/token
        now_ts = str(time.time())
        nonce = "nonce-redact-1"
        valid_sig = hmac.new(
            b"sentinel-signing-secret-999",
            f"{now_ts}.{nonce}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        tok_res = process_activities(
            make_v2_event(
                method="POST",
                raw_path="/auth/token",
                headers={
                    "X-Api-Key": "sentinel-api-key-999",
                    "X-Timestamp": now_ts,
                    "X-Nonce": nonce,
                    "X-Signature": valid_sig,
                },
            ),
            None,
        )
        assert tok_res["statusCode"] == 200
        minted_token = json.loads(tok_res["body"])["token"]

        # 5. GET /
        dash_res = process_activities(
            make_v2_event(
                method="GET",
                raw_path="/",
                headers={
                    "Authorization": f"Bearer {minted_token}",
                    "Cookie": "session=sentinel-cookie-999",
                },
            ),
            None,
        )
        assert dash_res["statusCode"] == 200

    all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    for forbidden in (
        "sentinel-webhook-secret-999",
        "sentinel-api-key-999",
        valid_sig,
        minted_token,
        "sentinel-cookie-999",
        "sentinel-oauth-code-999",
        "sentinel-access-token-999",
        form_token,
        "sentinel-signing-secret-999",
        "sentinel-oauth-client-secret-999",
        state_token,
        "Secret Run",
        "top_athletes",
    ):
        assert forbidden not in all_logs

    assert "[REDACTED]" in all_logs
    assert "request_id=" in all_logs
    assert "duration_ms=" in all_logs
    assert "body_length=" in all_logs


def test_http_500_sanitizes_internal_exception_details(dynamodb_mock, monkeypatch, caplog):
    import logging
    import urllib.parse
    from api.backend_source import process_activities
    from api.db import save_athlete
    from api.intervals_oauth import generate_name_token

    sentinel = "AccessDeniedException: arn:aws:dynamodb:eu-north-1:123456789012:table/ATHLETES_PROD"
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-oauth-secret")
    state_token, cookie_hdr = make_oauth_state_and_cookie("club1")

    with caplog.at_level(logging.ERROR):
        # 1. GET / unhandled error
        with patch("api.backend_source.services.build_dashboard_data", side_effect=RuntimeError(sentinel)):
            res_dash = process_activities(make_v2_event(method="GET", raw_path="/"), None)
        assert res_dash["statusCode"] == 500
        dash_body = json.loads(res_dash["body"])
        assert dash_body["error"] == "Internal Server Error"
        assert dash_body.get("request_id")
        assert sentinel not in res_dash["body"]

        # 2. GET /oauth/callback unexpected token exchange error
        with patch("api.backend_source.intervals_oauth.exchange_code_for_token", side_effect=RuntimeError(sentinel)):
            res_cb_tok = process_activities(
                make_v2_event(
                    method="GET",
                    raw_path="/oauth/callback",
                    query_params={"code": "abc", "state": state_token},
                    headers={"Cookie": cookie_hdr},
                ),
                None,
            )
        assert res_cb_tok["statusCode"] == 500
        assert sentinel not in res_cb_tok["body"]

        # 3. GET /oauth/callback DB error
        with patch(
            "api.backend_source.intervals_oauth.exchange_code_for_token",
            return_value={"access_token": "tok", "athlete_id": "i1", "intervals_username": "u1"},
        ), patch("api.backend_source.db.save_athlete", side_effect=RuntimeError(sentinel)):
            res_cb_db = process_activities(
                make_v2_event(
                    method="GET",
                    raw_path="/oauth/callback",
                    query_params={"code": "abc", "state": state_token},
                    headers={"Cookie": cookie_hdr},
                ),
                None,
            )
        assert res_cb_db["statusCode"] == 500
        assert sentinel not in res_cb_db["body"]

        # 4. POST /oauth/name DB error
        save_athlete("i_err_1", "err_handle", "club1")
        name_token = generate_name_token("i_err_1")
        with patch("api.backend_source.db.update_athlete_name", side_effect=RuntimeError(sentinel)):
            res_name = process_activities(
                make_v2_event(
                    method="POST",
                    raw_path="/oauth/name",
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    body=urllib.parse.urlencode({
                        "athlete_id": "i_err_1",
                        "club_id": "club1",
                        "token": name_token,
                        "name": "Valid Name",
                    }),
                ),
                None,
            )
        assert res_name["statusCode"] == 500
        assert sentinel not in res_name["body"]

    assert sentinel in caplog.text


def test_flask_dev_server_defaults_to_localhost_and_debug_off():
    from pathlib import Path
    from scripts.dev_server import resolve_server_config

    backend_source = Path("api/backend_source.py").read_text(encoding="utf-8")
    assert "sys.modules['api']" not in backend_source
    assert 'sys.modules["api"]' not in backend_source
    assert "from flask" not in backend_source
    assert 'if __name__ == "__main__":' not in backend_source

    dev_server_source = Path("scripts/dev_server.py").read_text(encoding="utf-8")
    assert 'host="0.0.0.0"' not in dev_server_source
    assert "debug=True" not in dev_server_source
    assert resolve_server_config({}) == ("127.0.0.1", 5000, False)
    assert resolve_server_config(
        {"FLASK_HOST": "0.0.0.0", "PORT": "5050", "FLASK_DEBUG": "true"}
    ) == ("0.0.0.0", 5050, True)


def test_options_and_webhook_bypass_rate_limit(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api import api_config as cfg

    monkeypatch.setattr(cfg, "RATE_LIMIT_MAX", 1)
    monkeypatch.setattr(cfg, "RATE_LIMIT_WINDOW", 60)
    monkeypatch.setattr(cfg, "INTERVALS_WEBHOOK_SECRET", "test-secret")

    ip = "198.51.100.77"
    assert process_activities(make_v2_event(method="GET", raw_path="/", source_ip=ip), None)["statusCode"] == 200
    assert process_activities(make_v2_event(method="GET", raw_path="/", source_ip=ip), None)["statusCode"] == 429

    # OPTIONS preflight and authenticated POST /webhook must not be blocked
    opt_res = process_activities(make_v2_event(method="OPTIONS", raw_path="/", source_ip=ip), None)
    assert opt_res["statusCode"] == 204

    wh_res = process_activities(
        make_v2_event(
            method="POST",
            raw_path="/webhook",
            source_ip=ip,
            body=json.dumps({"secret": "test-secret", "events": []}),
        ),
        None,
    )
    assert wh_res["statusCode"] == 200


def test_make_cors_headers_matrix(monkeypatch):
    from api.backend_source import _make_cors_headers
    from api import api_config as cfg

    # 1. Wildcard
    monkeypatch.setattr(cfg, "CORS_ALLOWED_ORIGINS", ["*"])
    assert _make_cors_headers("https://any.example.com")["Access-Control-Allow-Origin"] == "*"

    # 2. Restricted allowlist
    monkeypatch.setattr(cfg, "CORS_ALLOWED_ORIGINS", ["https://app.example.com", "https://pre.example.com"])

    allowed_headers = _make_cors_headers("https://pre.example.com")
    assert allowed_headers["Access-Control-Allow-Origin"] == "https://pre.example.com"
    assert allowed_headers["Vary"] == "Origin"

    disallowed_headers = _make_cors_headers("https://evil.example.com")
    assert "Access-Control-Allow-Origin" not in disallowed_headers
    assert disallowed_headers["Vary"] == "Origin"

    missing_origin_headers = _make_cors_headers(None)
    assert "Access-Control-Allow-Origin" not in missing_origin_headers
    assert missing_origin_headers["Vary"] == "Origin"

    # 3. Unset / empty allowlist fails closed
    monkeypatch.setattr(cfg, "CORS_ALLOWED_ORIGINS", [])
    empty_cfg_headers = _make_cors_headers("https://app.example.com")
    assert "Access-Control-Allow-Origin" not in empty_cfg_headers
    assert empty_cfg_headers["Vary"] == "Origin"


def test_parse_event_none_header_and_invalid_base64():
    from api.backend_source import _parse_event, process_activities

    parsed = _parse_event(
        make_v2_event(
            method="GET",
            raw_path="/",
            headers={"X-Empty": None, "Host": "example.com"},
        )
    )
    assert parsed["headers"]["x-empty"] == ""
    assert parsed["headers"]["host"] == "example.com"

    bad_b64_res = process_activities(
        make_v2_event(
            method="POST",
            raw_path="/webhook",
            body="!!!not-valid-base64!!!",
            is_base64=True,
        ),
        None,
    )
    assert bad_b64_res["statusCode"] == 400
    assert "Invalid base64" in json.loads(bad_b64_res["body"])["error"]

    bad_utf8_res = process_activities(
        make_v2_event(
            method="POST",
            raw_path="/webhook",
            body=base64.b64encode(b"\xff\xfe").decode("ascii"),
            is_base64=True,
        ),
        None,
    )
    assert bad_utf8_res["statusCode"] == 400


def test_oauth_start_and_csrf_end_to_end(dynamodb_mock, monkeypatch):
    import urllib.parse
    from api.backend_source import process_activities
    from api.db import get_athlete

    monkeypatch.setattr(config, "INTERVALS_CLIENT_ID", "client-123")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "oauth-secret-123")
    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "https://intervals.icu")
    monkeypatch.setattr(config, "ALLOWED_CLUBS", ["almas_inquietas"])

    # 1. Invalid or disallowed club returns 400
    for bad_club in ("../evil", "unlisted_club"):
        bad_start = process_activities(
            make_v2_event(
                method="GET",
                raw_path="/oauth/start",
                query_params={"club": bad_club},
                headers={"Host": "api.example.com"},
            ),
            None,
        )
        assert bad_start["statusCode"] == 400

    # 2. Valid GET /oauth/start redirects with signed state and HttpOnly cookie
    start_res = process_activities(
        make_v2_event(
            method="GET",
            raw_path="/oauth/start",
            query_params={"club": "almas_inquietas"},
            headers={"Host": "api.example.com", "X-Forwarded-Proto": "https"},
        ),
        None,
    )
    assert start_res["statusCode"] == 302
    assert start_res["headers"]["Cache-Control"] == "no-store"
    set_cookie = start_res["headers"]["Set-Cookie"]
    assert "oauth_state=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=Lax" in set_cookie
    assert "Secure" in set_cookie

    location = start_res["headers"]["Location"]
    parsed_loc = urllib.parse.urlparse(location)
    loc_qs = urllib.parse.parse_qs(parsed_loc.query)
    assert parsed_loc.netloc == "intervals.icu"
    assert parsed_loc.path == "/oauth/authorize"
    assert loc_qs["client_id"] == ["client-123"]
    assert loc_qs["redirect_uri"] == ["https://api.example.com/oauth/callback"]
    signed_state = loc_qs["state"][0]
    cookie_pair = set_cookie.split(";", 1)[0]

    # 3. Complete callback using exact signed state + cookie from /oauth/start
    with patch("api.backend_source.intervals_oauth.exchange_code_for_token") as mock_exchange:
        mock_exchange.return_value = {
            "access_token": "tok_secret_ignored",
            "athlete_id": "i_start_1",
            "intervals_username": "start_handle",
        }
        cb_res = process_activities(
            make_v2_event(
                method="GET",
                raw_path="/oauth/callback",
                query_params={"code": "code_ok", "state": signed_state},
                headers={"Cookie": cookie_pair, "X-Forwarded-Proto": "https"},
            ),
            None,
        )
    assert cb_res["statusCode"] == 200
    assert "Max-Age=0" in cb_res["headers"]["Set-Cookie"]
    athlete = get_athlete("i_start_1")
    assert athlete["clubs"] == ["almas_inquietas"]
    assert "access_token" not in athlete


def test_oauth_callback_rejects_csrf_attacks(monkeypatch):
    from api.backend_source import process_activities

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "oauth-secret-123")
    valid_state, valid_cookie = make_oauth_state_and_cookie("almas_inquietas")

    csrf_cases = [
        # Unsigned raw club_id as state
        ({"code": "abc", "state": "almas_inquietas"}, {"Cookie": valid_cookie}),
        # Tampered signed state
        ({"code": "abc", "state": valid_state + "tamper"}, {"Cookie": valid_cookie}),
        # Missing oauth_state cookie
        ({"code": "abc", "state": valid_state}, {}),
        # Mismatched oauth_state cookie
        ({"code": "abc", "state": valid_state}, {"Cookie": "oauth_state=wrong_nonce"}),
    ]

    with patch("api.backend_source.intervals_oauth.exchange_code_for_token") as mock_exchange:
        for query_params, headers in csrf_cases:
            res = process_activities(
                make_v2_event(
                    method="GET",
                    raw_path="/oauth/callback",
                    query_params=query_params,
                    headers=headers,
                ),
                None,
            )
            assert res["statusCode"] == 400
            assert "Invalid or expired authorization session" in res["body"]
        mock_exchange.assert_not_called()


def test_oauth_name_rejects_invalid_club_id(dynamodb_mock, monkeypatch):
    import urllib.parse
    from api.backend_source import process_activities
    from api.db import save_athlete
    from api.intervals_oauth import generate_name_token

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "oauth-secret-123")
    save_athlete("i_club_bad", "handle", "club_a")
    token = generate_name_token("i_club_bad")

    res = process_activities(
        make_v2_event(
            method="POST",
            raw_path="/oauth/name",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=urllib.parse.urlencode({
                "athlete_id": "i_club_bad",
                "club_id": "../evil",
                "token": token,
                "name": "Runner",
            }),
        ),
        None,
    )
    assert res["statusCode"] == 400
    assert "Invalid club identifier" in res["body"]


def test_webhook_mixed_valid_and_malformed_events_and_missing_athlete_id(dynamodb_mock, monkeypatch):
    from api.backend_source import process_activities
    from api.db import save_athlete, get_all_activities

    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "test-secret")
    save_athlete("i_mix_1", "mix_handle", "almas_inquietas", name="Mix Runner")

    payload = {
        "secret": "test-secret",
        "events": [
            # 1. Valid event before malformed ones
            {
                "athlete_id": "i_mix_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "mix_ok_1", "distance": 5000, "name": "Ok 1", "type": "Run"},
            },
            # 2. Missing / blank athlete_id -> must NOT increment processed
            {
                "athlete_id": "   ",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "mix_no_ath", "distance": 5000},
            },
            # 3. Malformed distance
            {
                "athlete_id": "i_mix_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "mix_bad_dist", "distance": "bad"},
            },
            # 4. Negative distance
            {
                "athlete_id": "i_mix_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "mix_neg_dist", "distance": -100},
            },
            # 5. NaN elevation
            {
                "athlete_id": "i_mix_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "mix_nan_elev", "distance": 1000, "total_elevation_gain": "NaN"},
            },
            # 6. Fractional moving_time
            {
                "athlete_id": "i_mix_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "mix_bad_time", "distance": 1000, "moving_time": "12.5"},
            },
            # 7. Valid event after malformed ones -> must still be saved
            {
                "athlete_id": "i_mix_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "mix_ok_2", "distance": 10000, "name": "Ok 2", "type": "Run"},
            },
        ],
    }

    response = process_activities(
        make_v2_event(method="POST", raw_path="/webhook", body=json.dumps(payload)),
        None,
    )
    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body == {
        "status": "ok",
        "processed": 6,
        "saved": 2,
        "errors": 4,
    }

    stored_ids = {act["activity_id"] for act in get_all_activities()}
    assert stored_ids == {"mix_ok_1", "mix_ok_2"}


def test_webhook_memoizes_athlete_lookup_within_batch(dynamodb_mock, monkeypatch):
    from unittest.mock import MagicMock
    from api import db
    from api.backend_source import process_activities

    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "test-secret")
    db.save_athlete("i_memo_1", "memo_handle", "almas_inquietas", name="Memo Runner")

    payload = {
        "secret": "test-secret",
        "events": [
            {
                "athlete_id": "i_memo_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "memo_1", "distance": 5000, "type": "Run"},
            },
            {
                "athlete_id": "i_memo_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "memo_2", "distance": 6000, "type": "Run"},
            },
            {
                "athlete_id": "i_memo_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "memo_3", "distance": 7000, "type": "Run"},
            },
            {
                "athlete_id": "i_unreg",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "memo_unreg_1", "distance": 1000, "type": "Run"},
            },
            {
                "athlete_id": "i_unreg",
                "type": "ACTIVITY_UPLOADED",
                "activity": {"id": "memo_unreg_2", "distance": 1000, "type": "Run"},
            },
        ],
    }

    wrapped_get = MagicMock(wraps=db.get_athlete)
    monkeypatch.setattr("api.backend_source.db.get_athlete", wrapped_get)

    res = process_activities(
        make_v2_event(method="POST", raw_path="/webhook", body=json.dumps(payload)),
        None,
    )
    assert res["statusCode"] == 200
    body = json.loads(res["body"])
    assert body["processed"] == 5
    assert body["saved"] == 3
    assert body["errors"] == 0
    assert wrapped_get.call_count == 2


def test_dashboard_emits_cache_control_headers(dynamodb_mock, monkeypatch):
    import hashlib
    import hmac
    import time
    from api.backend_source import process_activities

    # 1. Passthrough mode -> public short cache
    res_public = process_activities(make_v2_event(method="GET", raw_path="/"), None)
    assert res_public["statusCode"] == 200
    assert res_public["headers"]["Cache-Control"] == "public, max-age=30, stale-while-revalidate=60"

    # 2. Authenticated mode -> private cache
    monkeypatch.setattr(config, "API_KEY", "k1")
    monkeypatch.setattr(config, "API_SIGNING_SECRET", "s1")
    now_ts = str(time.time())
    nonce = "cache-nonce-1"
    sig = hmac.new(b"s1", f"{now_ts}.{nonce}".encode("utf-8"), hashlib.sha256).hexdigest()
    tok_res = process_activities(
        make_v2_event(
            method="POST",
            raw_path="/auth/token",
            headers={"x-api-key": "k1", "x-timestamp": now_ts, "x-nonce": nonce, "x-signature": sig},
        ),
        None,
    )
    token = json.loads(tok_res["body"])["token"]

    res_private = process_activities(
        make_v2_event(method="GET", raw_path="/", headers={"authorization": f"Bearer {token}"}),
        None,
    )
    assert res_private["statusCode"] == 200
    assert res_private["headers"]["Cache-Control"] == "private, max-age=30"
