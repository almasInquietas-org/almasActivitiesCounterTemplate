"""
db.py - DynamoDB Data Access Layer for ATHLETES and ACTIVITIES tables.
"""
from datetime import datetime, timezone
from decimal import Decimal
import math
from typing import Any
import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError
from api import api_config as config
from api.utils import normalize_utc_timestamp

CLUB_DATE_INDEX_NAME = "club_date_index"
ALL_CLUBS_SCOPE = "__ALL__"

ITEM_TYPE_ACTIVITY = "ACTIVITY"
ITEM_TYPE_CLUB_ACTIVITY = "CLUB_ACTIVITY"
ITEM_TYPE_CLUB_SUMMARY = "CLUB_SUMMARY"
ITEM_TYPE_ATHLETE_SUMMARY = "ATHLETE_SUMMARY"

CLUB_PK_PREFIX = "CLUB#"
SUMMARY_PK_PREFIX = "SUMMARY#CLUB#"
ATHLETE_STATS_PK_PREFIX = "ATHSTATS#"

ACTIVITY_PROJECTION_EXPRESSION = (
    "activity_id, source_activity_id, athlete_id, athlete, clubs, title, "
    "#t, sport_type, distance_km, moving_time_seconds, start_date, item_type"
)
ACTIVITY_PROJECTION_ATTR_NAMES = {"#t": "type"}
ATHLETE_STATS_PROJECTION_EXPRESSION = "athlete_id, current_km, last_increment, latest_name"

_dynamodb_resources: dict[str, Any] = {}


def make_club_gsi_pk(club_scope: str) -> str:
    """Return the GSI partition key for club activity queries."""
    return f"{CLUB_PK_PREFIX}{club_scope}"


def make_activity_gsi_sk(start_date: str, activity_id: str) -> str:
    """Return the GSI sort key ordering activities chronologically with deterministic tie-breaking."""
    return f"{start_date}#{activity_id}"


def make_club_activity_pk(club_id: str, activity_id: str) -> str:
    """Return the primary key for a per-club activity index projection item."""
    return f"{CLUB_PK_PREFIX}{club_id}#ACT#{activity_id}"


def make_club_summary_pk(club_scope: str) -> str:
    """Return the primary key for a materialized club summary counter item."""
    return f"{SUMMARY_PK_PREFIX}{club_scope}"


def make_athlete_stats_pk(club_scope: str, athlete_id: str) -> str:
    """Return the primary key for a materialized per-club athlete stats item."""
    return f"{ATHLETE_STATS_PK_PREFIX}{club_scope}#{athlete_id}"


def make_athlete_stats_gsi_pk(club_scope: str) -> str:
    """Return the GSI partition key for querying materialized athlete stats in a club scope."""
    return f"{ATHLETE_STATS_PK_PREFIX}{club_scope}"


def is_canonical_activity_item(item: dict) -> bool:
    """Return True only for canonical activity items (excluding index projections and summaries)."""
    item_type = item.get("item_type")
    if item_type is not None:
        return item_type == ITEM_TYPE_ACTIVITY
    raw_pk = str(item.get("activity_id") or "")
    return not raw_pk.startswith((CLUB_PK_PREFIX, SUMMARY_PK_PREFIX, ATHLETE_STATS_PK_PREFIX))


def is_missing_index_error(err: ClientError) -> bool:
    """Return True when a DynamoDB ClientError indicates club_date_index is unavailable."""
    return err.response.get("Error", {}).get("Code") in {"ValidationException", "ResourceNotFoundException"}


_is_missing_index_error = is_missing_index_error


def reset_dynamodb_resource() -> None:
    """Clear cached boto3 DynamoDB resources (used by test fixtures for moto isolation)."""
    _dynamodb_resources.clear()


def get_dynamodb_resource():
    """Returns a cached boto3 DynamoDB resource configured with current config region."""
    region = config.AWS_REGION
    resource = _dynamodb_resources.get(region)
    if resource is None:
        resource = boto3.resource("dynamodb", region_name=region)
        _dynamodb_resources[region] = resource
    return resource


def get_athletes_table():
    """Returns the DynamoDB Table resource for the ATHLETES table."""
    dynamodb = get_dynamodb_resource()
    return dynamodb.Table(config.ATHLETES_TABLE_NAME)


def get_athlete(athlete_id: str) -> dict | None:
    """
    Lookup athlete by athlete_id (PK) in ATHLETES table.
    Returns the athlete dict or None if not found.
    """
    table = get_athletes_table()
    response = table.get_item(Key={"athlete_id": str(athlete_id)})
    return response.get("Item")


def save_athlete(
    athlete_id: str,
    intervals_username: str,
    club_id: str = "",
    name: str | None = None,
) -> dict:
    """
    Atomically creates or updates the athlete item in ATHLETES_TABLE_NAME.
    Deduplicates club_id into the clubs list, preserves any existing custom
    display name unless explicitly provided, preserves unrelated attributes,
    and ensures plaintext access_token values are never persisted.
    Returns the stored item dictionary.
    """
    clean_athlete_id = str(athlete_id or "").strip()
    if not clean_athlete_id:
        raise ValueError("athlete_id cannot be empty")

    table = get_athletes_table()
    clean_club = (club_id or "").strip()
    clean_name = (name or "").strip() if name is not None else ""
    now_iso = datetime.now(timezone.utc).isoformat()

    expr_names = {"#n": "name"}
    expr_values: dict[str, object] = {
        ":username": str(intervals_username),
        ":updated_at": now_iso,
    }
    if clean_name:
        name_clause = "#n = :name"
        expr_values[":name"] = clean_name
    else:
        name_clause = "#n = if_not_exists(#n, :empty_name)"
        expr_values[":empty_name"] = ""

    base_set = f"intervals_username = :username, updated_at = :updated_at, {name_clause}"

    if clean_club:
        try:
            response = table.update_item(
                Key={"athlete_id": clean_athlete_id},
                UpdateExpression=(
                    f"SET {base_set}, "
                    "clubs = list_append(if_not_exists(clubs, :empty_list), :club_list) "
                    "REMOVE access_token"
                ),
                ConditionExpression="attribute_not_exists(clubs) OR NOT contains(clubs, :club)",
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues={
                    **expr_values,
                    ":empty_list": [],
                    ":club_list": [clean_club],
                    ":club": clean_club,
                },
                ReturnValues="ALL_NEW",
            )
            return response.get("Attributes", {})
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

        response = table.update_item(
            Key={"athlete_id": clean_athlete_id},
            UpdateExpression=f"SET {base_set} REMOVE access_token",
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
            ReturnValues="ALL_NEW",
        )
        return response.get("Attributes", {})

    response = table.update_item(
        Key={"athlete_id": clean_athlete_id},
        UpdateExpression=(
            f"SET {base_set}, clubs = if_not_exists(clubs, :empty_list) "
            "REMOVE access_token"
        ),
        ExpressionAttributeNames=expr_names,
        ExpressionAttributeValues={
            **expr_values,
            ":empty_list": [],
        },
        ReturnValues="ALL_NEW",
    )
    return response.get("Attributes", {})


def update_athlete_name(athlete_id: str, name: str) -> dict | None:
    """
    Updates the athlete's custom display name ('name') in ATHLETES_TABLE_NAME.
    Returns the updated athlete item, or None if athlete_id does not exist.
    """
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Athlete name cannot be empty")

    table = get_athletes_table()
    now_iso = datetime.now(timezone.utc).isoformat()

    try:
        response = table.update_item(
            Key={"athlete_id": str(athlete_id)},
            UpdateExpression="SET #n = :name, updated_at = :updated_at",
            ExpressionAttributeNames={"#n": "name"},
            ExpressionAttributeValues={
                ":name": clean_name,
                ":updated_at": now_iso,
            },
            ConditionExpression="attribute_exists(athlete_id)",
            ReturnValues="ALL_NEW",
        )
        return response.get("Attributes")
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return None
        raise


def get_athlete_display_name(athlete: dict | None) -> str:
    """
    Resolves the display name for an athlete record, preferring 'name',
    then 'intervals_username', then legacy 'athlete_name'.
    """
    if not athlete:
        return "Unknown Athlete"

    for key in ("name", "intervals_username", "athlete_name"):
        val = str(athlete.get(key) or "").strip()
        if val:
            return val

    return "Unknown Athlete"


def get_activities_table():
    """Returns the DynamoDB Table resource for the ACTIVITIES table."""
    dynamodb = get_dynamodb_resource()
    return dynamodb.Table(config.ACTIVITIES_TABLE_NAME)


def _parse_non_negative_decimal(
    raw_value: Any,
    field_name: str,
    *,
    scale: float = 1.0,
    default: Decimal = Decimal("0"),
) -> Decimal:
    """Parse a finite, non-negative numeric value into a 2-decimal Decimal."""
    if raw_value is None:
        return default
    if isinstance(raw_value, bool):
        raise ValueError(f"Invalid boolean value for '{field_name}'")
    try:
        if isinstance(raw_value, str):
            cleaned = raw_value.strip()
            if not cleaned:
                return default
            numeric = float(cleaned)
        elif isinstance(raw_value, (int, float, Decimal)):
            numeric = float(raw_value)
        else:
            raise ValueError(f"Invalid type for '{field_name}'")
    except (ValueError, TypeError) as err:
        raise ValueError(f"Invalid numeric value for '{field_name}'") from err

    if not math.isfinite(numeric) or numeric < 0:
        raise ValueError(f"'{field_name}' must be finite and non-negative")

    return Decimal(str(round(numeric / scale, 2)))


def _parse_non_negative_int(
    raw_value: Any,
    field_name: str,
    *,
    default: int = 0,
) -> int:
    """Parse a finite, non-negative integer value without accepting floats or booleans."""
    if raw_value is None:
        return default
    if isinstance(raw_value, bool):
        raise ValueError(f"Invalid boolean value for '{field_name}'")
    if isinstance(raw_value, int):
        value = raw_value
    elif isinstance(raw_value, float):
        if not math.isfinite(raw_value) or not raw_value.is_integer():
            raise ValueError(f"'{field_name}' must be an integer")
        value = int(raw_value)
    elif isinstance(raw_value, Decimal):
        if not raw_value.is_finite() or raw_value % 1 != 0:
            raise ValueError(f"'{field_name}' must be an integer")
        value = int(raw_value)
    elif isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned:
            return default
        try:
            value = int(cleaned)
        except ValueError as err:
            raise ValueError(f"Invalid integer value for '{field_name}'") from err
    else:
        raise ValueError(f"Invalid type for '{field_name}'")

    if value < 0:
        raise ValueError(f"'{field_name}' must be non-negative")
    return value


def normalize_activity_item(
    activity: dict[str, Any],
    athlete_id: str,
    athlete_name: str,
    clubs: list[str],
) -> dict[str, Any]:
    """
    Canonical write-ingress boundary translating external/webhook activity payloads
    and field aliases into the canonical DynamoDB ACTIVITY item schema.
    """
    raw_id = activity.get("id") if activity.get("id") is not None else activity.get("activity_id")
    if raw_id is None or str(raw_id).strip() == "":
        raise ValueError("Activity missing valid 'id'")

    activity_id = str(raw_id).strip()

    # Convert distance to km (Intervals.icu reports meters in 'distance')
    if activity.get("distance_km") is not None:
        dist_km = _parse_non_negative_decimal(
            activity.get("distance_km"),
            "distance_km",
            default=Decimal("0.00"),
        )
    elif activity.get("distance") is not None:
        dist_km = _parse_non_negative_decimal(
            activity.get("distance"),
            "distance",
            scale=1000.0,
            default=Decimal("0.00"),
        )
    else:
        dist_km = Decimal("0.00")

    elevation_gain = _parse_non_negative_decimal(
        activity.get("total_elevation_gain"),
        "total_elevation_gain",
        default=Decimal("0"),
    )

    moving_time = activity.get("moving_time_seconds")
    if moving_time is None:
        moving_time = activity.get("moving_time")
    moving_time_int = _parse_non_negative_int(moving_time, "moving_time", default=0)

    raw_start_date = activity.get("start_date") or activity.get("start_date_local") or ""
    start_date = normalize_utc_timestamp(raw_start_date)

    title = activity.get("title") or activity.get("name") or ""
    act_type = activity.get("type") or ""
    sport_type = activity.get("sport_type") or act_type
    clean_clubs = list(dict.fromkeys(str(c).strip() for c in (clubs or []) if str(c or "").strip()))

    return {
        "activity_id": activity_id,
        "athlete_id": str(athlete_id),
        "athlete": str(athlete_name),
        "clubs": clean_clubs,
        "title": str(title),
        "type": str(act_type),
        "sport_type": str(sport_type),
        "distance_km": dist_km,
        "moving_time_seconds": moving_time_int,
        "total_elevation_gain": elevation_gain,
        "start_date": start_date,
        "item_type": ITEM_TYPE_ACTIVITY,
        "gsi_pk": make_club_gsi_pk(ALL_CLUBS_SCOPE),
        "gsi_sk": make_activity_gsi_sk(start_date, activity_id),
    }


def resolve_canonical_activity(item: dict[str, Any]) -> dict[str, Any]:
    """
    Canonical read-boundary normalizer converting ACTIVITY items, CLUB_ACTIVITY
    projections, and legacy records into a consistent canonical dictionary.
    """
    raw_moving_time = item.get("moving_time_seconds")
    if raw_moving_time is None:
        raw_moving_time = item.get("moving_time", 0)

    act_type = str(item.get("type") or "")
    return {
        "activity_id": str(item.get("source_activity_id") or item.get("activity_id") or item.get("id") or ""),
        "athlete_id": str(item.get("athlete_id") or item.get("athlete") or "unknown"),
        "athlete": str(item.get("athlete") or "").strip(),
        "clubs": list(item.get("clubs") or []),
        "title": str(item.get("title") or item.get("name") or ""),
        "type": act_type,
        "sport_type": str(item.get("sport_type") or act_type),
        "distance_km": item.get("distance_km"),
        "moving_time_seconds": int(raw_moving_time or 0),
        "start_date": normalize_utc_timestamp(item.get("start_date") or item.get("start_date_local") or ""),
    }


def save_activity(
    activity: dict,
    athlete_id: str,
    athlete_name: str,
    clubs: list[str],
) -> bool:
    """
    Saves an activity in ACTIVITIES_TABLE_NAME idempotently.
    Uses ConditionExpression='attribute_not_exists(activity_id)'.
    Returns True if newly inserted, False if already exists.
    """
    item = normalize_activity_item(activity, athlete_id, athlete_name, clubs)
    table = get_activities_table()

    try:
        table.put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(activity_id)",
        )
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise

    _update_activity_indexes_and_summaries(table, item)
    return True


def _update_club_summary(table, club_scope: str, dist_km: Decimal, now_iso: str) -> None:
    """Atomically increment total_km and total_activities on a CLUB_SUMMARY item."""
    table.update_item(
        Key={"activity_id": make_club_summary_pk(club_scope)},
        UpdateExpression=(
            "SET item_type = :item_type, club_scope = :club_scope, updated_at = :now "
            "ADD total_km :dist_km, total_activities :one"
        ),
        ExpressionAttributeValues={
            ":item_type": ITEM_TYPE_CLUB_SUMMARY,
            ":club_scope": club_scope,
            ":now": now_iso,
            ":dist_km": dist_km,
            ":one": 1,
        },
    )


def _update_athlete_summary(table, club_scope: str, item: dict[str, Any], now_iso: str) -> None:
    """Atomically increment per-athlete distance and conditionally maintain latest increment/name."""
    norm_athlete_id = str(item.get("athlete_id") or item.get("athlete") or "unknown")
    clean_name = str(item.get("athlete") or "").strip()
    has_name = bool(clean_name and clean_name != "Unknown")
    act_key = str(item["gsi_sk"])
    dist_km: Decimal = item["distance_km"]
    stats_pk = make_athlete_stats_pk(club_scope, norm_athlete_id)

    table.update_item(
        Key={"activity_id": stats_pk},
        UpdateExpression=(
            "SET item_type = :item_type, club_scope = :club_scope, athlete_id = :athlete_id, "
            "gsi_pk = :gsi_pk, gsi_sk = :gsi_sk, updated_at = :now, "
            "latest_key = if_not_exists(latest_key, :act_key), "
            "last_increment = if_not_exists(last_increment, :dist_km), "
            "latest_name = if_not_exists(latest_name, :initial_name), "
            "latest_named_key = if_not_exists(latest_named_key, :initial_named_key) "
            "ADD current_km :dist_km, activity_count :one"
        ),
        ExpressionAttributeValues={
            ":item_type": ITEM_TYPE_ATHLETE_SUMMARY,
            ":club_scope": club_scope,
            ":athlete_id": norm_athlete_id,
            ":gsi_pk": make_athlete_stats_gsi_pk(club_scope),
            ":gsi_sk": norm_athlete_id,
            ":now": now_iso,
            ":act_key": act_key,
            ":dist_km": dist_km,
            ":initial_name": clean_name if has_name else "Unknown",
            ":initial_named_key": act_key if has_name else "",
            ":one": 1,
        },
    )

    try:
        table.update_item(
            Key={"activity_id": stats_pk},
            UpdateExpression="SET latest_key = :act_key, last_increment = :dist_km, updated_at = :now",
            ConditionExpression="latest_key < :act_key",
            ExpressionAttributeValues={
                ":act_key": act_key,
                ":dist_km": dist_km,
                ":now": now_iso,
            },
        )
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
            raise

    if has_name:
        try:
            table.update_item(
                Key={"activity_id": stats_pk},
                UpdateExpression="SET latest_named_key = :act_key, latest_name = :athlete_name, updated_at = :now",
                ConditionExpression="attribute_not_exists(latest_named_key) OR latest_named_key < :act_key",
                ExpressionAttributeValues={
                    ":act_key": act_key,
                    ":athlete_name": clean_name,
                    ":now": now_iso,
                },
            )
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise


def _update_activity_indexes_and_summaries(table, item: dict[str, Any]) -> None:
    """Write per-club GSI projections and update club/athlete materialized summaries."""
    now_iso = datetime.now(timezone.utc).isoformat()
    clean_clubs: list[str] = list(item.get("clubs") or [])
    activity_id = str(item["activity_id"])

    for club_id in clean_clubs:
        table.put_item(
            Item={
                "activity_id": make_club_activity_pk(club_id, activity_id),
                "source_activity_id": activity_id,
                "item_type": ITEM_TYPE_CLUB_ACTIVITY,
                "club_id": club_id,
                "gsi_pk": make_club_gsi_pk(club_id),
                "gsi_sk": item["gsi_sk"],
                "athlete_id": item["athlete_id"],
                "athlete": item["athlete"],
                "clubs": clean_clubs,
                "title": item["title"],
                "type": item["type"],
                "sport_type": item["sport_type"],
                "distance_km": item["distance_km"],
                "moving_time_seconds": item["moving_time_seconds"],
                "start_date": item["start_date"],
            }
        )

    for club_scope in (ALL_CLUBS_SCOPE, *clean_clubs):
        _update_club_summary(table, club_scope, item["distance_km"], now_iso)
        _update_athlete_summary(table, club_scope, item, now_iso)


def get_club_summary(club_filter: str = "") -> dict | None:
    """Fetch materialized CLUB_SUMMARY item in O(1) via GetItem."""
    table = get_activities_table()
    scope = (club_filter or "").strip() or ALL_CLUBS_SCOPE
    response = table.get_item(Key={"activity_id": make_club_summary_pk(scope)})
    return response.get("Item")


def query_athlete_stats_by_club(club_filter: str = "") -> list[dict]:
    """Query materialized ATHLETE_SUMMARY items for a club scope via club_date_index."""
    table = get_activities_table()
    scope = (club_filter or "").strip() or ALL_CLUBS_SCOPE
    query_kwargs: dict[str, Any] = {
        "IndexName": CLUB_DATE_INDEX_NAME,
        "KeyConditionExpression": Key("gsi_pk").eq(make_athlete_stats_gsi_pk(scope)),
        "ProjectionExpression": ATHLETE_STATS_PROJECTION_EXPRESSION,
    }
    items: list[dict] = []
    response = table.query(**query_kwargs)
    items.extend(response.get("Items", []))

    while "LastEvaluatedKey" in response:
        response = table.query(**{**query_kwargs, "ExclusiveStartKey": response["LastEvaluatedKey"]})
        items.extend(response.get("Items", []))

    return items


def query_activities_by_club(
    club_filter: str = "",
    *,
    start_date_utc: str = "",
    limit: int | None = None,
) -> list[dict]:
    """Query activities for a club scope ordered by descending start_date via club_date_index."""
    table = get_activities_table()
    scope = (club_filter or "").strip() or ALL_CLUBS_SCOPE
    key_expr = Key("gsi_pk").eq(make_club_gsi_pk(scope))
    if start_date_utc:
        key_expr = key_expr & Key("gsi_sk").gte(start_date_utc)

    query_kwargs: dict[str, Any] = {
        "IndexName": CLUB_DATE_INDEX_NAME,
        "KeyConditionExpression": key_expr,
        "ScanIndexForward": False,
        "ProjectionExpression": ACTIVITY_PROJECTION_EXPRESSION,
        "ExpressionAttributeNames": ACTIVITY_PROJECTION_ATTR_NAMES,
    }
    if limit is not None and limit > 0:
        query_kwargs["Limit"] = limit

    items: list[dict] = []
    response = table.query(**query_kwargs)
    items.extend(response.get("Items", []))

    while "LastEvaluatedKey" in response:
        if limit is not None and limit > 0 and len(items) >= limit:
            break
        paginated_kwargs = {**query_kwargs, "ExclusiveStartKey": response["LastEvaluatedKey"]}
        if limit is not None and limit > 0:
            paginated_kwargs["Limit"] = max(1, limit - len(items))
        response = table.query(**paginated_kwargs)
        items.extend(response.get("Items", []))

    if limit is not None and limit > 0:
        return items[:limit]
    return items


def get_all_activities(*, projected: bool = False) -> list[dict]:
    """
    Performs a paginated scan of ACTIVITIES_TABLE_NAME and returns canonical activity items.
    Excludes GSI projection and materialized summary items; optionally projects dashboard fields.
    """
    table = get_activities_table()
    scan_kwargs: dict[str, Any] = {
        "FilterExpression": Attr("item_type").not_exists() | Attr("item_type").eq(ITEM_TYPE_ACTIVITY),
    }
    if projected:
        scan_kwargs["ProjectionExpression"] = ACTIVITY_PROJECTION_EXPRESSION
        scan_kwargs["ExpressionAttributeNames"] = ACTIVITY_PROJECTION_ATTR_NAMES

    items = []
    response = table.scan(**scan_kwargs)
    items.extend(item for item in response.get("Items", []) if is_canonical_activity_item(item))

    while "LastEvaluatedKey" in response:
        response = table.scan(**{**scan_kwargs, "ExclusiveStartKey": response["LastEvaluatedKey"]})
        items.extend(item for item in response.get("Items", []) if is_canonical_activity_item(item))

    return items

