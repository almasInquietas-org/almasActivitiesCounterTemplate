"""
tests/test_intervals_oauth.py - Unit tests for api/intervals_oauth.py
"""
import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from api import api_config as config
from api.intervals_oauth import (
    OAuthError,
    exchange_code_for_token,
    generate_name_token,
    render_callback_html,
    verify_name_token,
)


def test_exchange_code_for_token_success(monkeypatch):
    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "http://localhost:8089")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_ID", "test-client-id")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-client-secret")

    mock_response_body = {
        "token_type": "Bearer",
        "access_token": "mock-access-token-12345",
        "scope": "ACTIVITY:READ",
        "athlete": {
            "id": "i2049151",
            "name": "Daniel Fernandez",
        },
    }

    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(mock_response_body).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        result = exchange_code_for_token("test-code-123")

        assert result == {
            "access_token": "mock-access-token-12345",
            "athlete_id": "i2049151",
            "intervals_username": "Daniel Fernandez",
        }

        mock_urlopen.assert_called_once()
        req = mock_urlopen.call_args[0][0]
        assert req.get_full_url() == "http://localhost:8089/api/oauth/token"
        assert req.method == "POST"
        assert req.get_header("Content-type") == "application/x-www-form-urlencoded"
        assert req.get_header("User-agent") == "AlmasActivitiesCounter/1.0"
        data_str = req.data.decode("utf-8")
        assert "client_id=test-client-id" in data_str
        assert "client_secret=test-client-secret" in data_str
        assert "code=test-code-123" in data_str


def test_exchange_code_for_token_custom_base_url_strips_trailing_slash(monkeypatch):
    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "https://custom.intervals.icu/")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_ID", "id")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "secret")

    mock_response_body = {
        "access_token": "tok",
        "athlete": {"id": "123", "name": "Athlete"},
    }
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(mock_response_body).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        exchange_code_for_token("abc")
        req = mock_urlopen.call_args[0][0]
        assert req.get_full_url() == "https://custom.intervals.icu/api/oauth/token"


def test_exchange_code_for_token_http_error(monkeypatch):
    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "http://localhost:8089")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_ID", "id")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "secret")

    error_response = io.BytesIO(b'{"error": "invalid_grant", "error_description": "Code expired"}')
    http_error = urllib.error.HTTPError(
        url="http://localhost:8089/api/oauth/token",
        code=400,
        msg="Bad Request",
        hdrs={},
        fp=error_response,
    )

    with patch("urllib.request.urlopen", side_effect=http_error):
        with pytest.raises(OAuthError) as exc_info:
            exchange_code_for_token("expired_code")
        assert "400" in str(exc_info.value)
        assert "invalid_grant" in str(exc_info.value)


def test_exchange_code_for_token_url_error(monkeypatch):
    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "http://unreachable:8089")
    url_error = urllib.error.URLError("Connection refused")

    with patch("urllib.request.urlopen", side_effect=url_error):
        with pytest.raises(OAuthError) as exc_info:
            exchange_code_for_token("some_code")
        assert "Connection refused" in str(exc_info.value)


def test_exchange_code_for_token_invalid_json(monkeypatch):
    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "http://localhost:8089")
    mock_resp = MagicMock()
    mock_resp.read.return_value = b"<html>Not JSON</html>"
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp):
        with pytest.raises(OAuthError) as exc_info:
            exchange_code_for_token("code123")
        assert "JSON" in str(exc_info.value) or "invalid" in str(exc_info.value).lower()


def test_exchange_code_for_token_missing_fields(monkeypatch):
    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "http://localhost:8089")
    # Payload missing 'athlete'
    mock_resp = MagicMock()
    mock_resp.read.return_value = b'{"access_token": "tok"}'
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp):
        with pytest.raises(OAuthError) as exc_info:
            exchange_code_for_token("code123")
        assert "athlete" in str(exc_info.value).lower()


def test_render_callback_html_success():
    html = render_callback_html(
        success=True,
        athlete_name="Daniel <script>alert(1)</script> Fernandez",
        club_id="club_&_more",
    )
    assert "<!DOCTYPE html>" in html
    assert "Daniel &lt;script&gt;alert(1)&lt;/script&gt; Fernandez" in html
    assert "club_&amp;_more" in html
    assert "<script>alert(1)</script>" not in html
    assert "Registration Successful" in html or "Registered" in html or "Welcome" in html
    assert "#0d9488" in html or "#14b8a6" in html or "teal" in html.lower()
    assert "<form" not in html


def test_render_callback_html_with_name_form_and_xss_escaping():
    html = render_callback_html(
        success=True,
        athlete_name='"><script>x</script>',
        intervals_username="icu_<user>",
        club_id="club_&_more",
        athlete_id="i123",
        name_token="tok_123",
        show_name_form=True,
        form_error="Bad <b>input</b>",
    )
    assert '<form method="POST" action="/oauth/name"' in html
    assert 'name="athlete_id" value="i123"' in html
    assert 'name="club_id" value="club_&amp;_more"' in html
    assert 'name="token" value="tok_123"' in html
    assert "icu_&lt;user&gt;" in html
    assert "Bad &lt;b&gt;input&lt;/b&gt;" in html
    assert "<script>x</script>" not in html


def test_name_token_generation_and_verification(monkeypatch):
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "oauth-secret-key")
    token = generate_name_token("i2049151", ttl_seconds=60)
    assert verify_name_token("i2049151", token) is True
    assert verify_name_token("i_other", token) is False
    assert verify_name_token("i2049151", token + "tamper") is False
    assert verify_name_token("i2049151", "malformed") is False

    expired_token = generate_name_token("i2049151", ttl_seconds=-10)
    assert verify_name_token("i2049151", expired_token) is False


def test_render_callback_html_error():
    html = render_callback_html(
        success=False,
        error_msg="Access denied: <b>invalid</b> token",
    )
    assert "<!DOCTYPE html>" in html
    assert "Registration Failed" in html or "Error" in html
    assert "Access denied: &lt;b&gt;invalid&lt;/b&gt; token" in html
    assert "<b>invalid</b>" not in html


def test_exchange_code_for_token_logs_never_leak_code_or_access_token(monkeypatch, caplog):
    import logging

    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "http://localhost:8089")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_ID", "test-client-id")
    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "test-client-secret")

    sentinel_code = "sentinel-auth-code-xyz"
    sentinel_token = "sentinel-access-token-xyz"

    def _mock_resp(raw_bytes: bytes):
        resp = MagicMock()
        resp.status = 200
        resp.read.return_value = raw_bytes
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = None
        return resp

    with caplog.at_level(logging.INFO):
        # 1. Successful exchange
        ok_payload = json.dumps({
            "access_token": sentinel_token,
            "athlete": {"id": "i2049151", "name": "Daniel Fernandez"},
        }).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_mock_resp(ok_payload)):
            res = exchange_code_for_token(sentinel_code)
        assert res["access_token"] == sentinel_token

        # 2. Missing athlete while access_token is present
        missing_athlete_payload = json.dumps({"access_token": sentinel_token}).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_mock_resp(missing_athlete_payload)):
            with pytest.raises(OAuthError) as exc1:
                exchange_code_for_token(sentinel_code)
        assert sentinel_token not in str(exc1.value)

        # 3. Missing athlete.id while access_token is present
        missing_id_payload = json.dumps({
            "access_token": sentinel_token,
            "athlete": {"name": "No ID"},
        }).encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_mock_resp(missing_id_payload)):
            with pytest.raises(OAuthError) as exc2:
                exchange_code_for_token(sentinel_code)
        assert sentinel_token not in str(exc2.value)

        # 4. Invalid JSON containing sentinel token
        bad_json_payload = f"not-json-{sentinel_token}".encode("utf-8")
        with patch("urllib.request.urlopen", return_value=_mock_resp(bad_json_payload)):
            with pytest.raises(OAuthError) as exc3:
                exchange_code_for_token(sentinel_code)
        assert sentinel_token not in str(exc3.value)

    assert sentinel_code not in caplog.text
    assert sentinel_token not in caplog.text
    assert "[OAuth Request]" in caplog.text
    assert "code=[REDACTED]" in caplog.text
    assert "[OAuth Response]" in caplog.text
    assert "body_length=" in caplog.text
    assert "[OAuth Success]" in caplog.text


def test_exchange_code_for_token_rejects_empty_athlete_id(monkeypatch):
    monkeypatch.setattr(config, "INTERVALS_OAUTH_BASE_URL", "http://localhost:8089")

    for bad_id in ("", "   "):
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({
            "access_token": "tok_123",
            "athlete": {"id": bad_id, "name": "Runner"},
        }).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = None

        with patch("urllib.request.urlopen", return_value=mock_resp):
            with pytest.raises(OAuthError) as exc_info:
                exchange_code_for_token("code123")
            assert "missing id" in str(exc_info.value).lower()


def test_registration_signing_key_fails_closed_when_secrets_unset(monkeypatch):
    from api.intervals_oauth import _get_registration_signing_key

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "")
    monkeypatch.setattr(config, "API_SIGNING_SECRET", "")
    monkeypatch.setattr(config, "INTERVALS_WEBHOOK_SECRET", "")

    with pytest.raises(RuntimeError):
        _get_registration_signing_key()
    with pytest.raises(RuntimeError):
        generate_name_token("i123")
    assert verify_name_token("i123", "abc.def") is False


def test_name_token_domain_separation_and_colon_in_athlete_id(monkeypatch):
    import base64
    import hashlib
    import hmac
    import time
    from api.intervals_oauth import generate_oauth_state

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "oauth-secret-key")

    # Colon in athlete_id must round-trip unambiguously
    tok = generate_name_token("i:123:456", ttl_seconds=60)
    assert verify_name_token("i:123:456", tok) is True
    assert verify_name_token("i:123", tok) is False

    # Token signed directly with raw secret (without domain derivation) must be rejected
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps({"sub": "i123", "exp": int(time.time()) + 60}, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii").rstrip("=")
    raw_sig = hmac.new(b"oauth-secret-key", payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    assert verify_name_token("i123", f"{payload_b64}.{raw_sig}") is False

    # State token signed under state domain must not verify as a name token
    state_token, _ = generate_oauth_state("club_a")
    assert verify_name_token("club_a", state_token) is False


def test_validate_club_id_and_oauth_state_lifecycle(monkeypatch):
    from api.intervals_oauth import generate_oauth_state, validate_club_id, verify_oauth_state

    monkeypatch.setattr(config, "INTERVALS_CLIENT_SECRET", "oauth-secret-key")

    assert validate_club_id("  almas_inquietas-2026  ") == "almas_inquietas-2026"
    for bad_club in ("", "   ", "../evil", "club space", "<script>", "a" * 65):
        with pytest.raises(ValueError):
            validate_club_id(bad_club)

    monkeypatch.setattr(config, "ALLOWED_CLUBS", ["almas_inquietas"])
    assert validate_club_id("almas_inquietas") == "almas_inquietas"
    with pytest.raises(ValueError):
        validate_club_id("other_club")

    state_token, nonce = generate_oauth_state("almas_inquietas", ttl_seconds=60)
    assert verify_oauth_state(state_token) == ("almas_inquietas", nonce)
    assert verify_oauth_state(state_token + "x") is None
    assert verify_oauth_state("almas_inquietas") is None

    expired_state, _ = generate_oauth_state("almas_inquietas", ttl_seconds=-10)
    assert verify_oauth_state(expired_state) is None


def test_render_callback_html_uses_escaped_config_title(monkeypatch):
    monkeypatch.setattr(config, "TITLE", "Club <Wave> & Friends")
    html_out = render_callback_html(success=True, athlete_name="Lucía", club_id="club_a")
    assert "<title>Registration Successful - Club &lt;Wave&gt; &amp; Friends</title>" in html_out
    assert '<div class="footer">Club &lt;Wave&gt; &amp; Friends &bull; Intervals.icu Activities Counter</div>' in html_out
    assert "Almas Inquietas" not in html_out
