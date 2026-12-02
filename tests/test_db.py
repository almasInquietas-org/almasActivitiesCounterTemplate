import pytest
from moto import mock_aws
from api import db, api_config


def test_get_athlete_not_found(dynamodb_mock):
    athlete = db.get_athlete("non_existent_id")
    assert athlete is None


def test_save_and_get_athlete(dynamodb_mock):
    athlete_data = db.save_athlete(
        athlete_id="i12345",
        intervals_username="dani_icu",
        club_id="almas_inquietas",
    )

    assert athlete_data["athlete_id"] == "i12345"
    assert athlete_data["intervals_username"] == "dani_icu"
    assert athlete_data["name"] == ""
    assert "access_token" not in athlete_data
    assert athlete_data["clubs"] == ["almas_inquietas"]
    assert "updated_at" in athlete_data

    # Retrieve from DB and verify
    fetched = db.get_athlete("i12345")
    assert fetched is not None
    assert fetched["athlete_id"] == "i12345"
    assert fetched["intervals_username"] == "dani_icu"
    assert fetched["name"] == ""
    assert "access_token" not in fetched
    assert fetched["clubs"] == ["almas_inquietas"]
    assert fetched["updated_at"] == athlete_data["updated_at"]


def test_save_athlete_multi_club_no_duplicates(dynamodb_mock):
    # Register first club
    db.save_athlete(
        athlete_id="i12345",
        intervals_username="dani_icu",
        club_id="club_a",
    )

    # Register same club again - should not duplicate
    updated_1 = db.save_athlete(
        athlete_id="i12345",
        intervals_username="dani_icu",
        club_id="club_a",
    )
    assert updated_1["clubs"] == ["club_a"]
    assert "access_token" not in updated_1

    # Register a second club
    updated_2 = db.save_athlete(
        athlete_id="i12345",
        intervals_username="dani_icu_updated",
        club_id="club_b",
    )
    assert "club_a" in updated_2["clubs"]
    assert "club_b" in updated_2["clubs"]
    assert len(updated_2["clubs"]) == 2
    assert updated_2["intervals_username"] == "dani_icu_updated"
    assert "access_token" not in updated_2

    # Verify via get_athlete
    fetched = db.get_athlete("i12345")
    assert fetched["clubs"] == updated_2["clubs"]
    assert fetched["intervals_username"] == "dani_icu_updated"
    assert "access_token" not in fetched


def test_save_athlete_preserves_existing_name_on_reregister(dynamodb_mock):
    db.save_athlete(
        athlete_id="i12345",
        intervals_username="handle_1",
        club_id="club_1",
    )
    db.update_athlete_name("i12345", "Daniel Fernandez")

    reregistered = db.save_athlete(
        athlete_id="i12345",
        intervals_username="handle_1",
        club_id="club_2",
    )
    assert reregistered["name"] == "Daniel Fernandez"
    assert reregistered["intervals_username"] == "handle_1"
    assert reregistered["clubs"] == ["club_1", "club_2"]


def test_save_athlete_preserves_extra_attributes_and_strips_legacy_access_token(dynamodb_mock):
    table = db.get_athletes_table()
    table.put_item(Item={
        "athlete_id": "i_legacy",
        "intervals_username": "old_handle",
        "athlete_name": "Legacy Display Name",
        "custom_meta": "keep-me",
        "access_token": "legacy-plaintext-secret",
        "clubs": ["club_1"],
    })

    updated = db.save_athlete(
        athlete_id="i_legacy",
        intervals_username="new_handle",
        club_id="club_2",
    )
    assert updated["intervals_username"] == "new_handle"
    assert updated["clubs"] == ["club_1", "club_2"]
    assert updated["athlete_name"] == "Legacy Display Name"
    assert updated["custom_meta"] == "keep-me"
    assert "access_token" not in updated

    fetched = db.get_athlete("i_legacy")
    assert fetched["athlete_name"] == "Legacy Display Name"
    assert fetched["custom_meta"] == "keep-me"
    assert "access_token" not in fetched


def test_save_athlete_empty_athlete_id_raises(dynamodb_mock):
    for bad_id in ("", "   "):
        with pytest.raises(ValueError):
            db.save_athlete(
                athlete_id=bad_id,
                intervals_username="handle",
                club_id="club_1",
            )


def test_save_athlete_empty_club_id(dynamodb_mock):
    # When club_id is empty or None
    result = db.save_athlete(
        athlete_id="i99999",
        intervals_username="Solo Athlete",
        club_id="",
    )
    assert result["clubs"] == []
    assert result["name"] == ""


def test_update_athlete_name_success(dynamodb_mock):
    db.save_athlete(
        athlete_id="i55555",
        intervals_username="runner_handle_99",
        club_id="almas_inquietas",
    )
    updated = db.update_athlete_name("i55555", "  Laura Martínez  ")
    assert updated is not None
    assert updated["name"] == "Laura Martínez"
    assert updated["intervals_username"] == "runner_handle_99"
    assert "access_token" not in updated
    assert updated["clubs"] == ["almas_inquietas"]

    fetched = db.get_athlete("i55555")
    assert fetched["name"] == "Laura Martínez"
    assert fetched["intervals_username"] == "runner_handle_99"


def test_update_athlete_name_not_found(dynamodb_mock):
    assert db.update_athlete_name("i_missing", "Nobody") is None


def test_update_athlete_name_empty_raises(dynamodb_mock):
    with pytest.raises(ValueError):
        db.update_athlete_name("i55555", "   ")


def test_get_athlete_display_name():
    assert db.get_athlete_display_name(None) == "Unknown Athlete"
    assert db.get_athlete_display_name({}) == "Unknown Athlete"
    assert db.get_athlete_display_name({
        "name": "Daniel Fernandez",
        "intervals_username": "dani_icu",
        "athlete_name": "Legacy",
    }) == "Daniel Fernandez"
    assert db.get_athlete_display_name({
        "name": "",
        "intervals_username": "dani_icu",
    }) == "dani_icu"
    assert db.get_athlete_display_name({
        "athlete_name": "Legacy Name",
    }) == "Legacy Name"


def test_save_activity_new(dynamodb_mock):
    from decimal import Decimal

    activity_data = {
        "id": "act_1001",
        "name": "Morning Run",
        "type": "Run",
        "sport_type": "Run",
        "distance": 10050.0,  # 10.05 km in meters
        "moving_time": 3600,
        "total_elevation_gain": 120.5,
        "start_date_local": "2026-10-24T08:00:00",
    }

    saved = db.save_activity(
        activity=activity_data,
        athlete_id="ath_1",
        athlete_name="Daniel Fernandez",
        clubs=["almas_inquietas"],
    )
    assert saved is True

    # Retrieve directly from DynamoDB
    table = db.get_activities_table()
    res = table.get_item(Key={"activity_id": "act_1001"})
    item = res.get("Item")
    assert item is not None
    assert item["activity_id"] == "act_1001"
    assert item["athlete_id"] == "ath_1"
    assert item["athlete"] == "Daniel Fernandez"
    assert item["clubs"] == ["almas_inquietas"]
    assert item["title"] == "Morning Run"
    assert item["type"] == "Run"
    assert item["sport_type"] == "Run"
    assert item["distance_km"] == Decimal("10.05")
    assert item["moving_time_seconds"] == 3600
    assert item["total_elevation_gain"] == Decimal("120.5")
    assert item["start_date"] == "2026-10-24T08:00:00Z"


def test_save_activity_idempotency_duplicate(dynamodb_mock):
    activity_data = {
        "id": 48566307,  # integer id converted to str
        "name": "Evening Ride",
        "type": "Ride",
        "distance": 25000,
        "start_date_local": "2026-10-24T18:00:00",
    }
    first_save = db.save_activity(
        activity=activity_data,
        athlete_id="ath_2",
        athlete_name="Maria Lopez",
        clubs=["almas_inquietas"],
    )
    assert first_save is True

    # Second save should detect attribute_not_exists condition failure and return False
    second_save = db.save_activity(
        activity=activity_data,
        athlete_id="ath_2",
        athlete_name="Maria Lopez",
        clubs=["almas_inquietas"],
    )
    assert second_save is False


def test_save_activity_fallback_fields(dynamodb_mock):
    from decimal import Decimal

    activity_data = {
        "id": "act_minimal",
        "distance_km": 5.25,  # already in km
        "start_date": "2026-10-23T10:00:00",
    }
    saved = db.save_activity(
        activity=activity_data,
        athlete_id="ath_3",
        athlete_name="Alex Runner",
        clubs=[],
    )
    assert saved is True
    table = db.get_activities_table()
    item = table.get_item(Key={"activity_id": "act_minimal"}).get("Item")
    assert item["distance_km"] == Decimal("5.25")
    assert item["start_date"] == "2026-10-23T10:00:00Z"
    assert item["title"] == ""
    assert item["type"] == ""
    assert item["sport_type"] == ""
    assert item["moving_time_seconds"] == 0
    assert item["total_elevation_gain"] == Decimal("0")


def test_save_activity_rejects_malformed_negative_and_non_finite_numbers(dynamodb_mock):
    invalid_payloads = [
        {"id": "bad_1", "distance": "bad"},
        {"id": "bad_2", "distance": -500},
        {"id": "bad_3", "distance": float("nan")},
        {"id": "bad_4", "distance": float("inf")},
        {"id": "bad_5", "distance_km": -1.5},
        {"id": "bad_6", "distance": True},
        {"id": "bad_7", "distance": 1000, "total_elevation_gain": "NaN"},
        {"id": "bad_8", "distance": 1000, "total_elevation_gain": -10},
        {"id": "bad_9", "distance": 1000, "moving_time": "12.5"},
        {"id": "bad_10", "distance": 1000, "moving_time": -30},
        {"id": "bad_11", "distance": 1000, "moving_time": False},
    ]
    for payload in invalid_payloads:
        with pytest.raises(ValueError):
            db.save_activity(
                activity=payload,
                athlete_id="ath_bad",
                athlete_name="Tester",
                clubs=["club_a"],
            )


def test_save_activity_prefers_utc_start_date_and_normalizes_offsets(dynamodb_mock):
    saved = db.save_activity(
        activity={
            "id": "act_tz",
            "distance": 5000,
            "start_date": "2026-10-24T09:00:00+02:00",
            "start_date_local": "2026-10-24T09:00:00",
        },
        athlete_id="ath_tz",
        athlete_name="TZ Runner",
        clubs=["club_a"],
    )
    assert saved is True
    item = db.get_activities_table().get_item(Key={"activity_id": "act_tz"}).get("Item")
    assert item["start_date"] == "2026-10-24T07:00:00Z"


def test_dynamodb_resource_pooled_per_region_and_resettable(monkeypatch):
    from unittest.mock import MagicMock

    db.reset_dynamodb_resource()
    mock_resource = MagicMock(side_effect=lambda service, region_name: MagicMock(region=region_name))
    monkeypatch.setattr(db.boto3, "resource", mock_resource)
    monkeypatch.setattr(api_config, "AWS_REGION", "eu-north-1")

    db.get_athletes_table()
    db.get_activities_table()
    db.get_athletes_table()
    assert mock_resource.call_count == 1

    monkeypatch.setattr(api_config, "AWS_REGION", "us-east-1")
    db.get_athletes_table()
    assert mock_resource.call_count == 2

    db.reset_dynamodb_resource()
    db.get_athletes_table()
    assert mock_resource.call_count == 3


def test_get_all_activities(dynamodb_mock):
    assert db.get_all_activities() == []

    # Insert 2 activities
    db.save_activity(
        activity={"id": "1", "distance": 5000, "start_date_local": "2026-10-20T00:00:00"},
        athlete_id="ath_1",
        athlete_name="Ath 1",
        clubs=["club_a"],
    )
    db.save_activity(
        activity={"id": "2", "distance": 10000, "start_date_local": "2026-10-21T00:00:00"},
        athlete_id="ath_2",
        athlete_name="Ath 2",
        clubs=["club_b"],
    )

    activities = db.get_all_activities()
    assert len(activities) == 2
    ids = {a["activity_id"] for a in activities}
    assert ids == {"1", "2"}
