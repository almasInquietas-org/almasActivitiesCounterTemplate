"""
scripts/backfill_activities_gsi.py - Idempotent backfill for club_date_index GSI
projections and materialized CLUB_SUMMARY / ATHLETE_SUMMARY items.

Usage:
    python scripts/backfill_activities_gsi.py --env dev --dry-run
    python scripts/backfill_activities_gsi.py --env pre
    python scripts/backfill_activities_gsi.py --env prod
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import os
from pathlib import Path
import sys
from typing import Any
import boto3

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from api import db  # noqa: E402
from api.utils import normalize_utc_timestamp  # noqa: E402

_TWO_PLACES = Decimal("0.01")


def _safe_decimal_km(raw_value: Any) -> Decimal:
    """Parse stored distance_km safely into a 2-decimal-place Decimal."""
    if raw_value is None or isinstance(raw_value, bool):
        return Decimal("0.00")
    try:
        dec = raw_value if isinstance(raw_value, Decimal) else Decimal(str(raw_value))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")
    if not dec.is_finite():
        return Decimal("0.00")
    return dec.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def resolve_activities_table(env: str, table_override: str = "", region: str = "eu-north-1"):
    """Resolve the target DynamoDB ACTIVITIES table resource."""
    cleaned_override = (table_override or "").strip()
    if cleaned_override:
        table_name = cleaned_override
    else:
        env_upper = env.strip().upper()
        table_name = (os.environ.get("ACTIVITIES_TABLE_NAME") or f"ACTIVITIES_{env_upper}").strip()
    dynamodb = boto3.resource("dynamodb", region_name=region)
    return dynamodb.Table(table_name)


def backfill_table(table, *, dry_run: bool = False) -> dict[str, int | bool]:
    """
    Scan canonical activity items once and idempotently backfill:
    - item_type, gsi_pk, and gsi_sk on each canonical ACTIVITY item
    - CLUB_ACTIVITY projection items for every club membership
    - CLUB_SUMMARY and ATHLETE_SUMMARY materialized items per club scope
    """
    canonical_items: list[dict[str, Any]] = []
    scan_kwargs: dict[str, Any] = {}
    response = table.scan(**scan_kwargs)
    canonical_items.extend(item for item in response.get("Items", []) if db.is_canonical_activity_item(item))

    while "LastEvaluatedKey" in response:
        response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        canonical_items.extend(item for item in response.get("Items", []) if db.is_canonical_activity_item(item))

    now_iso = datetime.now(timezone.utc).isoformat()
    canonical_updates: list[tuple[str, str, str]] = []
    club_activity_items: list[dict[str, Any]] = []
    club_totals: dict[str, dict[str, Any]] = {}
    athlete_stats: dict[tuple[str, str], dict[str, Any]] = {}

    for item in canonical_items:
        activity_id = str(item.get("activity_id") or "").strip()
        if not activity_id:
            continue

        raw_start = str(item.get("start_date") or "")
        utc_start = normalize_utc_timestamp(raw_start)
        gsi_pk = db.make_club_gsi_pk(db.ALL_CLUBS_SCOPE)
        gsi_sk = db.make_activity_gsi_sk(utc_start, activity_id)
        canonical_updates.append((activity_id, gsi_pk, gsi_sk))

        clean_clubs = list(dict.fromkeys(str(c).strip() for c in (item.get("clubs") or []) if str(c or "").strip()))
        dist_km = _safe_decimal_km(item.get("distance_km"))
        athlete_id = str(item.get("athlete_id") or item.get("athlete") or "unknown")
        athlete_name = str(item.get("athlete") or "").strip()
        has_name = bool(athlete_name and athlete_name != "Unknown")
        moving_time = item.get("moving_time_seconds")
        if moving_time is None:
            moving_time = item.get("moving_time", 0)
        act_type = str(item.get("type") or "")
        sport_type = str(item.get("sport_type") or act_type)
        title = str(item.get("title") or item.get("name") or "")

        for club_id in clean_clubs:
            club_activity_items.append({
                "activity_id": db.make_club_activity_pk(club_id, activity_id),
                "source_activity_id": activity_id,
                "item_type": db.ITEM_TYPE_CLUB_ACTIVITY,
                "club_id": club_id,
                "gsi_pk": db.make_club_gsi_pk(club_id),
                "gsi_sk": gsi_sk,
                "athlete_id": athlete_id,
                "athlete": athlete_name,
                "clubs": clean_clubs,
                "title": title,
                "type": act_type,
                "sport_type": sport_type,
                "distance_km": dist_km,
                "moving_time_seconds": int(moving_time or 0),
                "start_date": utc_start or raw_start,
            })

        for scope in (db.ALL_CLUBS_SCOPE, *clean_clubs):
            summary = club_totals.setdefault(
                scope,
                {"total_km": Decimal("0.00"), "total_activities": 0},
            )
            summary["total_km"] += dist_km
            summary["total_activities"] += 1

            key = (scope, athlete_id)
            stat = athlete_stats.get(key)
            if stat is None:
                athlete_stats[key] = {
                    "current_km": dist_km,
                    "activity_count": 1,
                    "latest_key": gsi_sk,
                    "last_increment": dist_km,
                    "latest_name": athlete_name if has_name else "Unknown",
                    "latest_named_key": gsi_sk if has_name else "",
                }
            else:
                stat["current_km"] += dist_km
                stat["activity_count"] += 1
                if gsi_sk > stat["latest_key"]:
                    stat["latest_key"] = gsi_sk
                    stat["last_increment"] = dist_km
                if has_name and gsi_sk > stat["latest_named_key"]:
                    stat["latest_named_key"] = gsi_sk
                    stat["latest_name"] = athlete_name

    if not dry_run:
        for activity_id, gsi_pk, gsi_sk in canonical_updates:
            table.update_item(
                Key={"activity_id": activity_id},
                UpdateExpression="SET item_type = :item_type, gsi_pk = :gsi_pk, gsi_sk = :gsi_sk",
                ExpressionAttributeValues={
                    ":item_type": db.ITEM_TYPE_ACTIVITY,
                    ":gsi_pk": gsi_pk,
                    ":gsi_sk": gsi_sk,
                },
            )

        with table.batch_writer() as batch:
            for club_item in club_activity_items:
                batch.put_item(Item=club_item)

            for scope, summary in club_totals.items():
                batch.put_item(
                    Item={
                        "activity_id": db.make_club_summary_pk(scope),
                        "item_type": db.ITEM_TYPE_CLUB_SUMMARY,
                        "club_scope": scope,
                        "total_km": summary["total_km"],
                        "total_activities": summary["total_activities"],
                        "updated_at": now_iso,
                    }
                )

            for (scope, athlete_id), stat in athlete_stats.items():
                batch.put_item(
                    Item={
                        "activity_id": db.make_athlete_stats_pk(scope, athlete_id),
                        "item_type": db.ITEM_TYPE_ATHLETE_SUMMARY,
                        "club_scope": scope,
                        "athlete_id": athlete_id,
                        "gsi_pk": db.make_athlete_stats_gsi_pk(scope),
                        "gsi_sk": athlete_id,
                        "current_km": stat["current_km"],
                        "activity_count": stat["activity_count"],
                        "latest_key": stat["latest_key"],
                        "last_increment": stat["last_increment"],
                        "latest_name": stat["latest_name"],
                        "latest_named_key": stat["latest_named_key"],
                        "updated_at": now_iso,
                    }
                )

    return {
        "activities_processed": len(canonical_updates),
        "club_index_items": len(club_activity_items),
        "club_summaries": len(club_totals),
        "athlete_summaries": len(athlete_stats),
        "dry_run": dry_run,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Idempotently backfill club_date_index GSI and materialized summaries.")
    parser.add_argument("--env", default="dev", choices=["dev", "pre", "prod"], help="Target environment")
    parser.add_argument("--table", default="", help="Optional explicit DynamoDB table name override")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "eu-north-1"), help="AWS region")
    parser.add_argument("--dry-run", action="store_true", help="Compute backfill counts without writing to DynamoDB")
    args = parser.parse_args()

    table = resolve_activities_table(args.env, table_override=args.table, region=args.region)
    stats = backfill_table(table, dry_run=args.dry_run)
    mode = "DRY-RUN" if args.dry_run else "APPLIED"
    print(
        f"[{mode}] {table.name}: activities={stats['activities_processed']}, "
        f"club_index_items={stats['club_index_items']}, "
        f"club_summaries={stats['club_summaries']}, "
        f"athlete_summaries={stats['athlete_summaries']}"
    )


if __name__ == "__main__":
    main()
