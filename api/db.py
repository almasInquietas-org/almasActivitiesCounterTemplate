"""
db.py - DynamoDB Data Access Layer for ATHLETES and ACTIVITIES tables.
"""
from datetime import datetime, timezone
from decimal import Decimal
import math
from typing import Any
import boto3
from botocore.exceptions import ClientError
from api import api_config as config
from api.utils import normalize_utc_timestamp

_dynamodb_resources: dict[str, Any] = {}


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
    raw_id = activity.get("id")
    if raw_id is None or str(raw_id).strip() == "":
        raise ValueError("Activity missing valid 'id'")

    table = get_activities_table()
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

    item = {
        "activity_id": activity_id,
        "athlete_id": str(athlete_id),
        "athlete": str(athlete_name),
        "clubs": list(clubs) if clubs else [],
        "title": str(title),
        "type": str(act_type),
        "sport_type": str(sport_type),
        "distance_km": dist_km,
        "moving_time_seconds": moving_time_int,
        "total_elevation_gain": elevation_gain,
        "start_date": start_date,
    }

    try:
        table.put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(activity_id)",
        )
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def get_all_activities() -> list[dict]:
    """
    Performs a full paginated scan of ACTIVITIES_TABLE_NAME and returns all items.
    """
    table = get_activities_table()
    items = []
    response = table.scan()
    items.extend(response.get("Items", []))

    while "LastEvaluatedKey" in response:
        response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))

    return items

