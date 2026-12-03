"""
Unit and integration tests for WireMock stubs and demo scripts.
"""
import json
import os
from unittest.mock import MagicMock, patch
import pytest

from api import api_config as config
from api import db


# ---------------------------------------------------------------------------
# Tests for WireMock JSON Mapping Files
# ---------------------------------------------------------------------------

def test_wiremock_compose_file_exists():
    compose_path = os.path.join("mocks", "docker-compose.yml")
    assert os.path.exists(compose_path), "mocks/docker-compose.yml must exist"
    with open(compose_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "wiremock" in content.lower()
    assert "8089" in content


def test_wiremock_mappings_valid_json():
    auth_mapping_path = os.path.join("mocks", "wiremock", "mappings", "oauth-authorize.json")
    token_mapping_path = os.path.join("mocks", "wiremock", "mappings", "oauth-token.json")

    assert os.path.exists(auth_mapping_path), f"{auth_mapping_path} must exist"
    assert os.path.exists(token_mapping_path), f"{token_mapping_path} must exist"

    # Verify oauth-authorize.json
    with open(auth_mapping_path, "r", encoding="utf-8") as f:
        auth_data = json.load(f)
    assert auth_data.get("request", {}).get("method") == "GET"
    assert auth_data.get("request", {}).get("urlPath") == "/oauth/authorize"
    assert auth_data.get("response", {}).get("status") == 302
    location_header = auth_data.get("response", {}).get("headers", {}).get("Location", "")
    assert "redirect_uri" in location_header or "{{request.query.redirect_uri}}" in location_header
    assert "code=" in location_header

    # Verify oauth-token.json
    with open(token_mapping_path, "r", encoding="utf-8") as f:
        token_data = json.load(f)

    # Could be a single mapping with mappings array or mapping file with list/dict
    mappings = token_data.get("mappings") if isinstance(token_data, dict) and "mappings" in token_data else [token_data]
    assert len(mappings) >= 2, "Must contain at least success and failure token stubs"

    statuses = [m.get("response", {}).get("status") for m in mappings]
    assert 200 in statuses, "Must contain 200 OK stub"
    assert 400 in statuses, "Must contain 400 Bad Request stub"


# ---------------------------------------------------------------------------
# Tests for scripts/seed_demo_data.py
# ---------------------------------------------------------------------------

def test_seed_demo_data_prod_safety_guard(monkeypatch):
    """Safety guard: seed_demo_data must raise ValueError for prod/non-allowlisted envs and any prod table name."""
    from scripts import seed_demo_data

    for bad_env in ("prod", "PROD", "staging", ""):
        with pytest.raises(ValueError):
            seed_demo_data.get_tables(bad_env)

    prod_table_names = (
        "ATHLETES_PROD",
        "PROD_ATHLETES",
        "ATHLETES_PRODUCTION",
        "activities_prod_v2",
    )
    for env_name in ("dev", "pre"):
        for table_name in prod_table_names:
            monkeypatch.setenv("ATHLETES_TABLE_NAME", table_name)
            monkeypatch.setenv("ACTIVITIES_TABLE_NAME", f"ACTIVITIES_{env_name.upper()}")
            with pytest.raises(ValueError):
                seed_demo_data.get_tables(env_name)

            monkeypatch.setenv("ATHLETES_TABLE_NAME", f"ATHLETES_{env_name.upper()}")
            monkeypatch.setenv("ACTIVITIES_TABLE_NAME", table_name)
            with pytest.raises(ValueError):
                seed_demo_data.seed(env=env_name, reset=True)


def test_seed_demo_data_main_exits_nonzero_on_safety_error(monkeypatch):
    """CLI main() must catch ValueError from safety guard and exit non-zero."""
    from scripts import seed_demo_data

    monkeypatch.setenv("ATHLETES_TABLE_NAME", "ATHLETES_PRODUCTION")
    monkeypatch.setattr("sys.argv", ["seed_demo_data.py", "--env", "dev", "--reset"])
    with pytest.raises(SystemExit) as exc_info:
        seed_demo_data.main()
    assert exc_info.value.code != 0


def test_seed_demo_data_populates_dev(dynamodb_mock, monkeypatch):
    """Running seed_demo_data against DEV populates athletes and activities."""
    from scripts import seed_demo_data

    # Use DEV tables initialized by dynamodb_mock
    monkeypatch.setenv("ATHLETES_TABLE_NAME", "ATHLETES_DEV")
    monkeypatch.setenv("ACTIVITIES_TABLE_NAME", "ACTIVITIES_DEV")
    monkeypatch.setattr(config, "ATHLETES_TABLE_NAME", "ATHLETES_DEV")
    monkeypatch.setattr(config, "ACTIVITIES_TABLE_NAME", "ACTIVITIES_DEV")

    # Run seeder with reset
    result = seed_demo_data.seed(env="dev", reset=True, club="almas_inquietas")

    assert result["athletes_count"] >= 12
    assert result["activities_count"] >= 40

    # Verify DB content
    activities = db.get_all_activities()
    assert len(activities) >= 40

    # Verify sport types variety
    types = {a.get("type") for a in activities}
    assert {"Run", "Ride"}.issubset(types)

    # Verify all seeded activities fall within the past 7 days
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    week_ago = now - timedelta(days=7)
    for act in activities:
        act_dt = datetime.strptime(act["start_date"], "%Y-%m-%dT%H:%M:%S")
        assert week_ago <= act_dt <= now, f"Activity {act['activity_id']} date {act['start_date']} outside past 7 days"

    # Verify athlete lookup
    ath = db.get_athlete("i_demo_01")
    assert ath is not None
    assert ath["intervals_username"] == "intervals_i_demo_01"
    assert ath["name"] == "Daniel Fernández"
    assert "almas_inquietas" in ath.get("clubs", [])


def test_seed_demo_data_reset_clears_old(dynamodb_mock, monkeypatch):
    """Verify --reset flag wipes existing records before seeding."""
    from scripts import seed_demo_data

    monkeypatch.setenv("ATHLETES_TABLE_NAME", "ATHLETES_DEV")
    monkeypatch.setenv("ACTIVITIES_TABLE_NAME", "ACTIVITIES_DEV")
    monkeypatch.setattr(config, "ATHLETES_TABLE_NAME", "ATHLETES_DEV")
    monkeypatch.setattr(config, "ACTIVITIES_TABLE_NAME", "ACTIVITIES_DEV")

    # First seed
    seed_demo_data.seed(env="dev", reset=True)
    count_1 = len(db.get_all_activities())

    # Second seed with reset should restore clean state without ballooning count
    seed_demo_data.seed(env="dev", reset=True)
    count_2 = len(db.get_all_activities())
    assert count_1 == count_2


# ---------------------------------------------------------------------------
# Tests for scripts/simulate_webhook.py
# ---------------------------------------------------------------------------

def test_simulate_webhook_sends_valid_payload():
    """Simulate webhook constructs proper JSON and sends POST."""
    from scripts import simulate_webhook

    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.read.return_value = json.dumps({"status": "ok", "processed": 1, "saved": 1}).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        status, body = simulate_webhook.send_webhook(
            url="http://127.0.0.1:5000",
            secret="dev-webhook-secret",
            athlete_id="i_demo_01",
            activity_title="Live Demo Ride",
            act_type="Ride",
            km=25.4,
        )

        assert status == 200
        assert body.get("status") == "ok"
        mock_urlopen.assert_called_once()
        req = mock_urlopen.call_args[0][0]
        assert req.get_full_url() == "http://127.0.0.1:5000/webhook"
        assert req.method == "POST"

        payload = json.loads(req.data.decode("utf-8"))
        assert payload["secret"] == "dev-webhook-secret"
        events = payload["events"]
        assert len(events) == 1
        assert events[0]["athlete_id"] == "i_demo_01"
        assert events[0]["activity"]["name"] == "Live Demo Ride"
        assert events[0]["activity"]["distance"] == 25400
        assert events[0]["activity"]["type"] == "Ride"
        assert str(events[0]["activity"]["id"]).startswith("demo_live_")
        assert events[0]["timestamp"].endswith("Z")
        assert events[0]["activity"]["start_date_local"].endswith("Z")


def test_simulate_webhook_generates_distinct_ids_and_utc_timestamps():
    """Back-to-back send_webhook() calls must produce unique IDs and UTC ISO-8601 timestamps."""
    from scripts import simulate_webhook

    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.read.return_value = json.dumps({"status": "ok"}).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        simulate_webhook.send_webhook(url="http://127.0.0.1:5000", secret="s")
        simulate_webhook.send_webhook(url="http://127.0.0.1:5000", secret="s")

    assert mock_urlopen.call_count == 2
    p1 = json.loads(mock_urlopen.call_args_list[0][0][0].data.decode("utf-8"))
    p2 = json.loads(mock_urlopen.call_args_list[1][0][0].data.decode("utf-8"))
    id1 = p1["events"][0]["activity"]["id"]
    id2 = p2["events"][0]["activity"]["id"]
    assert id1 != id2
    assert id1.startswith("demo_live_") and id2.startswith("demo_live_")
    assert p1["events"][0]["timestamp"].endswith("Z")
    assert p1["events"][0]["activity"]["start_date_local"].endswith("Z")


def test_simulate_webhook_resolve_target_config(monkeypatch):
    """Verify resolve_target_config handles --env pre env vars and missing config."""
    from scripts import simulate_webhook

    monkeypatch.delenv("PRE_API_URL", raising=False)
    monkeypatch.delenv("API_URL", raising=False)
    monkeypatch.delenv("PRE_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("INTERVALS_WEBHOOK_SECRET", raising=False)

    with pytest.raises(ValueError):
        simulate_webhook.resolve_target_config("pre", None, None)

    monkeypatch.setenv("PRE_API_URL", "https://pre.example.invalid")
    monkeypatch.setenv("INTERVALS_WEBHOOK_SECRET", "pre-secret-123")
    url, secret = simulate_webhook.resolve_target_config("pre", None, None)
    assert url == "https://pre.example.invalid"
    assert secret == "pre-secret-123"

