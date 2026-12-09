import pytest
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

    projected = db.get_all_activities(projected=True)
    assert len(projected) == 2
    assert {a["activity_id"] for a in projected} == {"1", "2"}


def test_save_activity_writes_gsi_projections_and_materialized_summaries(dynamodb_mock):
    from decimal import Decimal

    saved = db.save_activity(
        activity={
            "id": "act_multi_1",
            "name": "Cross Club Ride",
            "type": "Ride",
            "distance": 15250,
            "start_date": "2026-10-25T09:00:00Z",
        },
        athlete_id="ath_1",
        athlete_name="Laura Martinez",
        clubs=["club_a", "club_b", "club_a"],
    )
    assert saved is True

    table = db.get_activities_table()
    canonical = table.get_item(Key={"activity_id": "act_multi_1"}).get("Item")
    assert canonical["item_type"] == db.ITEM_TYPE_ACTIVITY
    assert canonical["gsi_pk"] == "CLUB#__ALL__"
    assert canonical["gsi_sk"] == "2026-10-25T09:00:00Z#act_multi_1"
    assert canonical["clubs"] == ["club_a", "club_b"]

    for club in ("club_a", "club_b"):
        proj = table.get_item(Key={"activity_id": db.make_club_activity_pk(club, "act_multi_1")}).get("Item")
        assert proj is not None
        assert proj["item_type"] == db.ITEM_TYPE_CLUB_ACTIVITY
        assert proj["source_activity_id"] == "act_multi_1"
        assert proj["gsi_pk"] == f"CLUB#{club}"

    for scope in (db.ALL_CLUBS_SCOPE, "club_a", "club_b"):
        summary = db.get_club_summary("" if scope == db.ALL_CLUBS_SCOPE else scope)
        assert summary is not None
        assert summary["total_km"] == Decimal("15.25")
        assert summary["total_activities"] == 1

        ath_stats = db.query_athlete_stats_by_club("" if scope == db.ALL_CLUBS_SCOPE else scope)
        assert len(ath_stats) == 1
        assert ath_stats[0]["athlete_id"] == "ath_1"
        assert ath_stats[0]["current_km"] == Decimal("15.25")
        assert ath_stats[0]["last_increment"] == Decimal("15.25")
        assert ath_stats[0]["latest_name"] == "Laura Martinez"

    # Zero-club activity updates __ALL__ without failing
    assert db.save_activity(
        activity={"id": "act_solo", "distance": 4750, "start_date": "2026-10-26T08:00:00Z"},
        athlete_id="ath_2",
        athlete_name="Solo Runner",
        clubs=[],
    ) is True
    assert db.get_club_summary()["total_km"] == Decimal("20.00")
    assert db.get_club_summary()["total_activities"] == 2
    assert len(db.get_all_activities()) == 2


def test_duplicate_save_activity_does_not_double_increment_summaries(dynamodb_mock):
    from decimal import Decimal

    payload = {
        "id": "act_dup_99",
        "name": "Tempo Run",
        "type": "Run",
        "distance": 12000,
        "start_date": "2026-10-25T07:00:00Z",
    }
    assert db.save_activity(payload, "ath_1", "Dani", ["club_a"]) is True
    assert db.save_activity(payload, "ath_1", "Dani", ["club_a"]) is False

    summary_all = db.get_club_summary()
    summary_club = db.get_club_summary("club_a")
    assert summary_all["total_km"] == Decimal("12.00")
    assert summary_all["total_activities"] == 1
    assert summary_club["total_km"] == Decimal("12.00")
    assert summary_club["total_activities"] == 1

    ath_stats = db.query_athlete_stats_by_club("club_a")
    assert len(ath_stats) == 1
    assert ath_stats[0]["current_km"] == Decimal("12.00")


def test_out_of_order_save_activity_preserves_newest_increment_and_name(dynamodb_mock):
    from decimal import Decimal

    assert db.save_activity(
        activity={"id": "act_newer", "distance": 18000, "start_date": "2026-10-26T10:00:00Z"},
        athlete_id="ath_ooo",
        athlete_name="Daniel Fernandez",
        clubs=["club_a"],
    ) is True
    assert db.save_activity(
        activity={"id": "act_older", "distance": 5000, "start_date": "2026-10-20T10:00:00Z"},
        athlete_id="ath_ooo",
        athlete_name="old_handle",
        clubs=["club_a"],
    ) is True

    stats = db.query_athlete_stats_by_club("club_a")
    assert len(stats) == 1
    assert stats[0]["current_km"] == Decimal("23.00")
    assert stats[0]["last_increment"] == Decimal("18.00")
    assert stats[0]["latest_name"] == "Daniel Fernandez"


def test_query_activities_by_club_filters_dates_and_limits_descending(dynamodb_mock):
    db.save_activity(
        activity={"id": "a1", "distance": 5000, "start_date": "2026-10-18T08:00:00Z"},
        athlete_id="ath_1",
        athlete_name="Ath 1",
        clubs=["club_a"],
    )
    db.save_activity(
        activity={"id": "a2", "distance": 8000, "start_date": "2026-10-20T08:00:00Z"},
        athlete_id="ath_1",
        athlete_name="Ath 1",
        clubs=["club_a", "club_b"],
    )
    db.save_activity(
        activity={"id": "a3", "distance": 10000, "start_date": "2026-10-22T08:00:00Z"},
        athlete_id="ath_2",
        athlete_name="Ath 2",
        clubs=["club_a"],
    )

    top_two = db.query_activities_by_club("club_a", limit=2)
    assert [row["source_activity_id"] for row in top_two] == ["a3", "a2"]

    since_oct20 = db.query_activities_by_club("", start_date_utc="2026-10-20T00:00:00Z")
    assert [row["activity_id"] for row in since_oct20] == ["a3", "a2"]

    club_b = db.query_activities_by_club("club_b")
    assert [row["source_activity_id"] for row in club_b] == ["a2"]


def test_normalize_activity_item_canonical_schema_and_aliases():
    from decimal import Decimal

    from_intervals = db.normalize_activity_item(
        activity={
            "id": 9001,
            "name": "Evening Gravel",
            "type": "GravelRide",
            "distance": 15250,
            "moving_time": 2700,
            "total_elevation_gain": 310,
            "start_date_local": "2026-10-27T18:00:00",
        },
        athlete_id="ath_9",
        athlete_name="Clara",
        clubs=["club_a", "club_a", " club_b ", ""],
    )
    assert from_intervals["activity_id"] == "9001"
    assert from_intervals["title"] == "Evening Gravel"
    assert from_intervals["sport_type"] == "GravelRide"
    assert from_intervals["distance_km"] == Decimal("15.25")
    assert from_intervals["moving_time_seconds"] == 2700
    assert from_intervals["total_elevation_gain"] == Decimal("310.0")
    assert from_intervals["start_date"] == "2026-10-27T18:00:00Z"
    assert from_intervals["clubs"] == ["club_a", "club_b"]
    assert from_intervals["item_type"] == db.ITEM_TYPE_ACTIVITY
    assert from_intervals["gsi_pk"] == "CLUB#__ALL__"
    assert from_intervals["gsi_sk"] == "2026-10-27T18:00:00Z#9001"

    from_canonical = db.normalize_activity_item(
        activity={
            "activity_id": "act_canon_1",
            "title": "Canonical Run",
            "type": "Run",
            "sport_type": "TrailRun",
            "distance_km": Decimal("10.50"),
            "moving_time_seconds": 3000,
            "start_date": "2026-10-28T09:00:00+02:00",
        },
        athlete_id="ath_10",
        athlete_name="Marco",
        clubs=["club_a"],
    )
    assert from_canonical["activity_id"] == "act_canon_1"
    assert from_canonical["distance_km"] == Decimal("10.50")
    assert from_canonical["moving_time_seconds"] == 3000
    assert from_canonical["start_date"] == "2026-10-28T07:00:00Z"

    with pytest.raises(ValueError):
        db.normalize_activity_item({"name": "No ID"}, "ath_1", "Marco", [])
    with pytest.raises(ValueError):
        db.normalize_activity_item({"id": "bad_dist", "distance": -50}, "ath_1", "Marco", [])


def test_resolve_canonical_activity_unifies_projections_and_legacy_items():
    from decimal import Decimal

    resolved_projection = db.resolve_canonical_activity({
        "activity_id": "CLUB#club_a#ACT#act_77",
        "source_activity_id": "act_77",
        "athlete_id": "ath_7",
        "athlete": " Elena ",
        "clubs": ["club_a"],
        "title": "Club Ride",
        "type": "Ride",
        "distance_km": Decimal("42.00"),
        "moving_time_seconds": 5400,
        "start_date": "2026-10-28T10:00:00Z",
    })
    assert resolved_projection == {
        "activity_id": "act_77",
        "athlete_id": "ath_7",
        "athlete": "Elena",
        "clubs": ["club_a"],
        "title": "Club Ride",
        "type": "Ride",
        "sport_type": "Ride",
        "distance_km": Decimal("42.00"),
        "moving_time_seconds": 5400,
        "start_date": "2026-10-28T10:00:00Z",
    }

    resolved_legacy = db.resolve_canonical_activity({
        "id": "legacy_1",
        "athlete": "Legacy Runner",
        "name": "Old Format Run",
        "type": "Run",
        "distance_km": Decimal("8.00"),
        "moving_time": 2400,
        "start_date_local": "2026-10-28T08:30:00",
    })
    assert resolved_legacy["activity_id"] == "legacy_1"
    assert resolved_legacy["athlete_id"] == "Legacy Runner"
    assert resolved_legacy["title"] == "Old Format Run"
    assert resolved_legacy["moving_time_seconds"] == 2400
    assert resolved_legacy["start_date"] == "2026-10-28T08:30:00Z"
