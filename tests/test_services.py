from decimal import Decimal
from api import services


def test_build_dashboard_data_empty(monkeypatch):
    monkeypatch.setattr("api.services.get_all_activities", lambda: [])
    monkeypatch.setattr("api.services.config.GOAL_KM", 1000.0)
    monkeypatch.setattr("api.services.config.TITLE", "Test Club")
    monkeypatch.setattr("api.services.config.CHECKPOINTS", [250.0, 500.0, 750.0])

    data = services.build_dashboard_data()
    assert data["total_km"] == 0.0
    assert data["total_activities"] == 0
    assert data["top_athletes"] == []
    assert data["last_activities"] == []
    assert data["config"]["goal_km"] == 1000.0
    assert data["config"]["title"] == "Test Club"
    assert data["config"]["checkpoints"] == [250.0, 500.0, 750.0]


def test_build_dashboard_data_goal_km_none(monkeypatch):
    monkeypatch.setattr("api.services.get_all_activities", lambda: [])
    monkeypatch.setattr("api.services.config.GOAL_KM", None)
    monkeypatch.setattr("api.services.config.CHECKPOINTS", [250.0, 500.0])

    data = services.build_dashboard_data()
    assert data["config"]["goal_km"] is None
    # Section 6 contract: checkpoints empty list if goal_km is null
    assert data["config"]["checkpoints"] == []


def test_build_dashboard_data_collision_free_ranking(monkeypatch):
    """
    Two athletes with the same name 'Alex Smith' but different athlete_id.
    They must be ranked independently!
    """
    raw_activities = [
        {
            "activity_id": "act_1",
            "athlete_id": "id_101",
            "athlete": "Alex Smith",
            "clubs": ["almas_inquietas"],
            "title": "Run 1",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("15.50"),
            "moving_time_seconds": 3600,
            "total_elevation_gain": Decimal("100"),
            "start_date": "2026-10-20T10:00:00",
        },
        {
            "activity_id": "act_2",
            "athlete_id": "id_101",
            "athlete": "Alex Smith",
            "clubs": ["almas_inquietas"],
            "title": "Run 2",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("10.00"),
            "moving_time_seconds": 2400,
            "total_elevation_gain": Decimal("50"),
            "start_date": "2026-10-22T10:00:00",
        },
        {
            "activity_id": "act_3",
            "athlete_id": "id_102",  # Different person with same display name
            "athlete": "Alex Smith",
            "clubs": ["almas_inquietas"],
            "title": "Alex 2 Run",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("20.00"),
            "moving_time_seconds": 4500,
            "total_elevation_gain": Decimal("120"),
            "start_date": "2026-10-21T10:00:00",
        },
    ]

    monkeypatch.setattr("api.services.get_all_activities", lambda: raw_activities)

    data = services.build_dashboard_data()
    assert data["total_km"] == 45.5
    assert data["total_activities"] == 3
    assert len(data["top_athletes"]) == 2

    # id_101 has 15.5 + 10.0 = 25.5 km, lastIncrement = 10.0 (from 2026-10-22)
    # id_102 has 20.0 km, lastIncrement = 20.0
    first = data["top_athletes"][0]
    second = data["top_athletes"][1]

    assert first["athlete_name"] == "Alex Smith"
    assert first["currentKm"] == 25.5
    assert first["lastIncrement"] == 10.0

    assert second["athlete_name"] == "Alex Smith"
    assert second["currentKm"] == 20.0
    assert second["lastIncrement"] == 20.0


def test_build_dashboard_data_club_filter(monkeypatch):
    raw_activities = [
        {
            "activity_id": "act_1",
            "athlete_id": "id_1",
            "athlete": "Ath 1",
            "clubs": ["club_a"],
            "title": "Run A",
            "type": "Run",
            "distance_km": Decimal("10.00"),
            "start_date": "2026-10-20T10:00:00",
        },
        {
            "activity_id": "act_2",
            "athlete_id": "id_2",
            "athlete": "Ath 2",
            "clubs": ["club_b"],
            "title": "Run B",
            "type": "Run",
            "distance_km": Decimal("15.00"),
            "start_date": "2026-10-21T10:00:00",
        },
    ]
    monkeypatch.setattr("api.services.get_all_activities", lambda: raw_activities)

    data_a = services.build_dashboard_data(club_filter="club_a")
    assert data_a["total_km"] == 10.0
    assert data_a["total_activities"] == 1
    assert len(data_a["top_athletes"]) == 1
    assert data_a["top_athletes"][0]["athlete_name"] == "Ath 1"

    data_b = services.build_dashboard_data(club_filter="club_b")
    assert data_b["total_km"] == 15.0
    assert data_b["total_activities"] == 1


def test_build_dashboard_data_filters_and_last_activities(monkeypatch):
    raw_activities = [
        {
            "activity_id": "act_1",
            "athlete_id": "id_1",
            "athlete": "Runner 1",
            "title": "Morning [skip] Run",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("5.0"),
            "start_date": "2026-10-20T10:00:00",
        },
        {
            "activity_id": "act_2",
            "athlete_id": "id_1",
            "athlete": "Runner 1",
            "title": "Morning Swim",
            "type": "Swim",
            "sport_type": "Swim",
            "distance_km": Decimal("2.0"),
            "start_date": "2026-10-21T10:00:00",
        },
        {
            "activity_id": "act_3",
            "athlete_id": "id_1",
            "athlete": "Runner 1",
            "title": "Valid Run Old",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("10.0"),
            "start_date": "2026-10-15T10:00:00",  # before START_DATE
        },
        {
            "activity_id": "act_4",
            "athlete_id": "id_1",
            "athlete": "Runner 1",
            "title": "Valid Run New",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("12.0"),
            "moving_time_seconds": 3600,
            "start_date": "2026-10-22T10:00:00",
        },
    ]
    monkeypatch.setattr("api.services.get_all_activities", lambda: raw_activities)
    monkeypatch.setattr("api.services.config.ACT_TYPE_FILTER", "Run")
    monkeypatch.setattr("api.services.config.ACT_TITLE_FILTER", "[skip]")
    monkeypatch.setattr("api.services.config.START_DATE", "2026-10-18")
    monkeypatch.setattr("api.services.config.LAST_ACT", 5)

    data = services.build_dashboard_data()
    assert data["total_km"] == 12.0
    assert data["total_activities"] == 1
    assert len(data["last_activities"]) == 1
    assert data["last_activities"][0]["id"] == "act_4"
    assert data["last_activities"][0]["date"] == "2026-10-22T10:00:00Z"
    assert data["last_activities"][0]["distance_km"] == 12.0


def test_start_date_excludes_undated_and_respects_utc_offsets(monkeypatch):
    raw_activities = [
        {
            "activity_id": "act_missing_date",
            "athlete_id": "id_1",
            "athlete": "Runner 1",
            "title": "Undated Run",
            "type": "Run",
            "distance_km": Decimal("50.0"),
            "start_date": "",
        },
        {
            "activity_id": "act_before_utc",
            "athlete_id": "id_1",
            "athlete": "Runner 1",
            "title": "Late Local Oct 17 UTC",
            "type": "Run",
            "distance_km": Decimal("7.0"),
            "start_date": "2026-10-18T00:30:00+02:00",  # 2026-10-17T22:30:00Z
        },
        {
            "activity_id": "act_after_utc",
            "athlete_id": "id_1",
            "athlete": "Runner 1",
            "title": "Valid Oct 18 UTC",
            "type": "Run",
            "distance_km": Decimal("11.0"),
            "start_date": "2026-10-18T02:30:00+02:00",  # 2026-10-18T00:30:00Z
        },
    ]
    monkeypatch.setattr("api.services.get_all_activities", lambda: raw_activities)
    monkeypatch.setattr("api.services.config.START_DATE", "2026-10-18")

    data = services.build_dashboard_data()
    assert data["total_km"] == 11.0
    assert data["total_activities"] == 1
    assert [a["id"] for a in data["last_activities"]] == ["act_after_utc"]
    assert data["last_activities"][0]["date"] == "2026-10-18T00:30:00Z"


def test_leaderboard_athlete_name_deterministic_from_newest_activity(monkeypatch):
    older = {
        "activity_id": "act_old",
        "athlete_id": "i_ath_1",
        "athlete": "old_handle",
        "title": "Old Run",
        "type": "Run",
        "distance_km": Decimal("5.0"),
        "start_date": "2026-10-20T09:00:00+02:00",  # 07:00Z
    }
    newer = {
        "activity_id": "act_new",
        "athlete_id": "i_ath_1",
        "athlete": "Daniel Fernandez",
        "title": "New Run",
        "type": "Run",
        "distance_km": Decimal("12.5"),
        "start_date": "2026-10-20T08:30:00Z",  # 08:30Z (newer than 07:00Z)
    }

    for scan_order in ([older, newer], [newer, older]):
        monkeypatch.setattr("api.services.get_all_activities", lambda acts=scan_order: acts)
        data = services.build_dashboard_data()
        assert len(data["top_athletes"]) == 1
        assert data["top_athletes"][0]["athlete_name"] == "Daniel Fernandez"
        assert data["top_athletes"][0]["lastIncrement"] == 12.5


def test_decimal_aggregation_avoids_float_drift(monkeypatch):
    raw_activities = [
        {
            "activity_id": f"act_drift_{idx}",
            "athlete_id": "ath_drift",
            "athlete": "Decimal Runner",
            "title": "Micro Run",
            "type": "Run",
            "distance_km": Decimal("0.11"),
            "start_date": f"2026-10-20T00:{idx // 60:02d}:{idx % 60:02d}Z",
        }
        for idx in range(1000)
    ]
    monkeypatch.setattr("api.services.get_all_activities", lambda: raw_activities)

    data = services.build_dashboard_data()
    assert data["total_km"] == 110.0
    assert data["total_activities"] == 1000
    assert data["top_athletes"][0]["currentKm"] == 110.0
    assert data["top_athletes"][0]["lastIncrement"] == 0.11


def test_filter_criteria_compiled_once_and_matches_filters(monkeypatch):
    monkeypatch.setattr("api.services.config.CLUB_FILTER", "almas_inquietas")
    monkeypatch.setattr("api.services.config.ACT_TYPE_FILTER", "Run, VirtualRun")
    monkeypatch.setattr("api.services.config.ACT_TITLE_FILTER", "[private]")
    monkeypatch.setattr("api.services.config.START_DATE", "2026-10-18")

    criteria = services.FilterCriteria.from_config(club_filter="override_club")
    assert criteria.target_club == "override_club"
    assert criteria.allowed_types == frozenset({"run", "virtualrun"})
    assert criteria.title_exclusion == "[private]"
    assert criteria.start_date_utc == "2026-10-18T00:00:00Z"

    assert services._matches_filters(
        {
            "clubs": ["override_club"],
            "type": "VirtualRun",
            "title": "Morning Spin",
            "start_date": "2026-10-18T08:00:00Z",
        },
        criteria=criteria,
    ) is True
    assert services._matches_filters(
        {
            "clubs": ["override_club"],
            "type": "Run",
            "title": "Morning [PRIVATE] Run",
            "start_date": "2026-10-18T08:00:00Z",
        },
        criteria=criteria,
    ) is False


def test_moto_dashboard_parity_with_legacy_aggregation(dynamodb_mock, monkeypatch):
    from api import db

    db.save_activity(
        activity={
            "id": "act_1",
            "name": "Shared Morning Run",
            "type": "Run",
            "distance": 10250,
            "moving_time": 3600,
            "start_date": "2026-10-20T08:00:00Z",
        },
        athlete_id="id_101",
        athlete_name="Alex Smith",
        clubs=["club_a", "club_b"],
    )
    db.save_activity(
        activity={
            "id": "act_2",
            "name": "Club A Tempo",
            "type": "Run",
            "distance": 5100,
            "moving_time": 1800,
            "start_date": "2026-10-22T08:00:00Z",
        },
        athlete_id="id_101",
        athlete_name="Alex Smith",
        clubs=["club_a"],
    )
    db.save_activity(
        activity={
            "id": "act_3",
            "name": "Collision Ride [skip]",
            "type": "Ride",
            "distance": 20500,
            "moving_time": 4200,
            "start_date": "2026-10-23T08:00:00Z",
        },
        athlete_id="id_102",
        athlete_name="Alex Smith",
        clubs=["club_b"],
    )
    db.save_activity(
        activity={
            "id": "act_4",
            "name": "Solo Walk",
            "type": "Walk",
            "distance": 3150,
            "moving_time": 2100,
            "start_date": "2026-10-24T08:00:00Z",
        },
        athlete_id="id_103",
        athlete_name="Solo Runner",
        clubs=[],
    )

    canonical_items = db.get_all_activities()
    for club in (None, "club_a", "club_b"):
        actual = services.build_dashboard_data(club_filter=club)
        expected = services._aggregate_activities(canonical_items, services.FilterCriteria.from_config(club_filter=club))
        assert actual == expected
        assert all(not item["id"].startswith("CLUB#") for item in actual["last_activities"])

    # Verify Tier 2 GSI Query path with dynamic filters matches legacy aggregation too
    monkeypatch.setattr("api.services.config.ACT_TYPE_FILTER", "Run,Ride")
    monkeypatch.setattr("api.services.config.ACT_TITLE_FILTER", "[skip]")
    monkeypatch.setattr("api.services.config.START_DATE", "2026-10-20")
    for club in (None, "club_a", "club_b"):
        actual = services.build_dashboard_data(club_filter=club)
        expected = services._aggregate_activities(canonical_items, services.FilterCriteria.from_config(club_filter=club))
        assert actual == expected


def _install_table_spy(monkeypatch, db_module, real_table):
    """Wrap a boto3 Table resource with MagicMock spies on scan, query, and get_item."""
    from unittest.mock import MagicMock

    scan_spy = MagicMock(side_effect=real_table.scan)
    query_spy = MagicMock(side_effect=real_table.query)
    get_item_spy = MagicMock(side_effect=real_table.get_item)

    class _SpyTable:
        def __getattr__(self, name):
            if name == "scan":
                return scan_spy
            if name == "query":
                return query_spy
            if name == "get_item":
                return get_item_spy
            return getattr(real_table, name)

    monkeypatch.setattr(db_module, "get_activities_table", lambda: _SpyTable())
    return scan_spy, query_spy, get_item_spy


def test_moto_dashboard_uses_bounded_reads_and_zero_scans(dynamodb_mock, monkeypatch):
    from api import db

    for idx in range(25):
        clubs = ["club_a", "club_b"] if idx % 2 == 0 else ["club_a"]
        db.save_activity(
            activity={
                "id": f"act_scale_{idx:02d}",
                "name": f"Workout {idx}",
                "type": "Run",
                "distance": 4000 + idx * 100,
                "start_date": f"2026-10-{(idx % 20) + 1:02d}T08:00:00Z",
            },
            athlete_id=f"ath_{idx % 4}",
            athlete_name=f"Athlete {idx % 4}",
            clubs=clubs,
        )

    real_table = dynamodb_mock.Table("ACTIVITIES_DEV")
    scan_spy, query_spy, get_item_spy = _install_table_spy(monkeypatch, db, real_table)
    monkeypatch.setattr("api.services.config.LAST_ACT", 5)

    for club in (None, "club_a"):
        scan_spy.reset_mock()
        query_spy.reset_mock()
        get_item_spy.reset_mock()

        data = services.build_dashboard_data(club_filter=club)
        assert len(data["last_activities"]) == 5
        assert scan_spy.call_count == 0
        assert get_item_spy.call_count == 1
        assert query_spy.call_count == 2
        assert any(call.kwargs.get("Limit") == 5 for call in query_spy.call_args_list)

    # Empty / non-existent club returns empty dashboard with zero scans
    scan_spy.reset_mock()
    query_spy.reset_mock()
    empty = services.build_dashboard_data(club_filter="ghost_club")
    assert empty["total_km"] == 0.0
    assert empty["total_activities"] == 0
    assert empty["top_athletes"] == []
    assert empty["last_activities"] == []
    assert scan_spy.call_count == 0
    assert query_spy.call_count == 1

    # Filtered request (START_DATE) queries club_date_index with ProjectionExpression and 0 scans
    scan_spy.reset_mock()
    query_spy.reset_mock()
    monkeypatch.setattr("api.services.config.START_DATE", "2026-10-10")
    filtered = services.build_dashboard_data(club_filter="club_a")
    assert filtered["total_activities"] > 0
    assert scan_spy.call_count == 0
    assert query_spy.call_count >= 1
    assert "ProjectionExpression" in query_spy.call_args_list[0].kwargs


def test_webhook_updates_materialized_dashboard_without_scan(dynamodb_mock, monkeypatch):
    import json
    from api import db
    from api.backend_source import process_activities

    monkeypatch.setattr("api.backend_source.config.INTERVALS_WEBHOOK_SECRET", "wh-secret")
    db.save_athlete("i_wh_1", "wh_user", "club_x", name="Elena Gomez")

    payload = {
        "secret": "wh-secret",
        "events": [
            {
                "athlete_id": "i_wh_1",
                "type": "ACTIVITY_UPLOADED",
                "activity": {
                    "id": "wh_act_1",
                    "name": "Webhook Ride",
                    "type": "Ride",
                    "distance": 32500,
                    "moving_time": 4500,
                    "start_date": "2026-10-25T09:30:00Z",
                },
            }
        ],
    }
    resp = process_activities(
        {
            "version": "2.0",
            "requestContext": {"http": {"method": "POST", "sourceIp": "127.0.0.1"}},
            "rawPath": "/webhook",
            "headers": {"content-type": "application/json"},
            "body": json.dumps(payload),
        },
        None,
    )
    assert resp["statusCode"] == 200

    real_table = dynamodb_mock.Table("ACTIVITIES_DEV")
    scan_spy, _, _ = _install_table_spy(monkeypatch, db, real_table)

    dash = services.build_dashboard_data(club_filter="club_x")
    assert dash["total_km"] == 32.5
    assert dash["total_activities"] == 1
    assert dash["top_athletes"][0]["athlete_name"] == "Elena Gomez"
    assert dash["last_activities"][0]["id"] == "wh_act_1"
    assert scan_spy.call_count == 0


def test_fallback_projected_scan_when_gsi_missing(dynamodb_mock, monkeypatch):
    from api import db

    legacy_table = dynamodb_mock.create_table(
        TableName="ACTIVITIES_LEGACY",
        KeySchema=[{"AttributeName": "activity_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "activity_id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    legacy_table.wait_until_exists()
    legacy_table.put_item(
        Item={
            "activity_id": "legacy_1",
            "athlete_id": "ath_leg",
            "athlete": "Legacy Runner",
            "clubs": ["club_legacy"],
            "title": "Legacy Run",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("14.50"),
            "moving_time_seconds": 3600,
            "start_date": "2026-10-19T08:00:00Z",
        }
    )

    monkeypatch.setattr("api.db.config.ACTIVITIES_TABLE_NAME", "ACTIVITIES_LEGACY")
    scan_spy, _, _ = _install_table_spy(monkeypatch, db, legacy_table)

    data = services.build_dashboard_data(club_filter="club_legacy")
    assert data["total_km"] == 14.5
    assert data["total_activities"] == 1
    assert data["top_athletes"][0]["athlete_name"] == "Legacy Runner"
    assert data["last_activities"][0]["id"] == "legacy_1"
    assert scan_spy.call_count == 1
    assert "ProjectionExpression" in scan_spy.call_args_list[0].kwargs


def test_backfill_activities_gsi_idempotent_and_dry_run(dynamodb_mock, monkeypatch):
    from api import db
    from scripts.backfill_activities_gsi import backfill_table

    table = db.get_activities_table()
    table.put_item(
        Item={
            "activity_id": "raw_1",
            "athlete_id": "ath_1",
            "athlete": "Backfill Runner",
            "clubs": ["club_bf"],
            "title": "Old Run",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("10.00"),
            "moving_time_seconds": 3000,
            "start_date": "2026-10-19T08:00:00",
        }
    )
    table.put_item(
        Item={
            "activity_id": "raw_2",
            "athlete_id": "ath_1",
            "athlete": "Backfill Runner",
            "clubs": ["club_bf"],
            "title": "New Run",
            "type": "Run",
            "sport_type": "Run",
            "distance_km": Decimal("5.50"),
            "moving_time_seconds": 1500,
            "start_date": "2026-10-21T09:00:00+02:00",
        }
    )

    dry_stats = backfill_table(table, dry_run=True)
    assert dry_stats["activities_processed"] == 2
    assert db.get_club_summary("club_bf") is None

    first_stats = backfill_table(table, dry_run=False)
    second_stats = backfill_table(table, dry_run=False)
    assert first_stats["activities_processed"] == 2
    assert second_stats["activities_processed"] == 2

    scan_spy, _, _ = _install_table_spy(monkeypatch, db, table)

    dash = services.build_dashboard_data(club_filter="club_bf")
    assert dash["total_km"] == 15.5
    assert dash["total_activities"] == 2
    assert dash["top_athletes"][0]["currentKm"] == 15.5
    assert dash["top_athletes"][0]["lastIncrement"] == 5.5
    assert [act["id"] for act in dash["last_activities"]] == ["raw_2", "raw_1"]
    assert scan_spy.call_count == 0
