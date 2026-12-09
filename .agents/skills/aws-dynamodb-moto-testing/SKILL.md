---
name: aws-dynamodb-moto-testing
description: >-
  Guidelines and patterns for AWS Lambda Function URLs (v1.0 and v2.0), DynamoDB
  operations with boto3 (ATHLETES and ACTIVITIES tables), Decimal conversion,
  idempotent conditional writes, and local unit testing with pytest and moto.
  Use when editing api/db.py, api/services.py, api/backend_source.py, or tests/conftest.py.
---

# AWS Lambda, DynamoDB & Moto Testing Skill

## 1. Package & DynamoDB Conventions (`api/db.py`)

### Package-Qualified Imports & Local Dev Runner
- Always use package-qualified imports (`from api import ...`) across `api/`, `tests/`, and `scripts/` — never add `sys.modules['api']` shims.
- Lambda zips package `api/` intact with handler `api.backend_source.process_activities`.
- For local HTTP development, run `python scripts/dev_server.py` (do not embed Flask runners in `api/backend_source.py`).

### Table Access Pattern
Resolve tables via `get_athletes_table()` and `get_activities_table()` using pooled `get_dynamodb_resource()` (cached by `config.AWS_REGION`, cleared via `reset_dynamodb_resource()` in test fixtures) and `config.ATHLETES_TABLE_NAME` / `config.ACTIVITIES_TABLE_NAME`.

### Table 1: `ATHLETES_<ENV>` (PK: `athlete_id` [String])
- **Upsert Athlete & Club Membership (`save_athlete`):**
  - Fetch existing record (or use `update_item` / `put_item`) so that `clubs` remains a deduplicated list of strings (e.g., `["almas_inquietas", "secondary_club"]`).
  - Always store `athlete_id` as `str`, `athlete_name` as `str`, `access_token` as `str`, `clubs` as `list[str]`, and `updated_at` as ISO 8601 UTC string.
- **Lookup Athlete (`get_athlete`):**
  - Use `table.get_item(Key={'athlete_id': str(athlete_id)})` for $O(1)$ retrieval during webhook ingestion.
  - Return `response.get('Item')` (or `None` if not found).

### Table 2: `ACTIVITIES_<ENV>` (PK: `activity_id` [String], GSI: `club_date_index`)
- **GSI Schema (`club_date_index`):**
  - Partition key: `gsi_pk` (`S`), Sort key: `gsi_sk` (`S`), Projection: `ALL`.
- **Single-Table Item Types (`item_type`):**
  1. `ACTIVITY` (`activity_id = "<id>"`): Canonical activity record. Indexed under `gsi_pk = "CLUB#__ALL__"`, `gsi_sk = "<start_date>#<activity_id>"`.
  2. `CLUB_ACTIVITY` (`activity_id = "CLUB#<club_id>#ACT#<activity_id>"`, `source_activity_id = "<activity_id>"`): Per-club GSI projection (`gsi_pk = "CLUB#<club_id>"`, `gsi_sk = "<start_date>#<activity_id>"`). Always resolve canonical ID via `source_activity_id` or `activity_id` in `services.py`.
  3. `CLUB_SUMMARY` (`activity_id = "SUMMARY#CLUB#<scope>"`, no `gsi_pk` so sparse GSI excludes it): Atomic `ADD total_km, total_activities` counters for `__ALL__` and each club.
  4. `ATHLETE_SUMMARY` (`activity_id = "ATHSTATS#<scope>#<athlete_id>"`, `gsi_pk = "ATHSTATS#<scope>"`, `gsi_sk = "<athlete_id>"`): Atomic `ADD current_km, activity_count` plus conditional `latest_key < :act_key` updates for `last_increment` and `latest_named_key < :act_key` updates for `latest_name`.
- **Numeric Types in DynamoDB:**
  - `boto3` rejects Python `float` types. Always convert floats via `Decimal(str(round(val, 2)))`.
  - Distance from Intervals.icu is in **meters**; convert to km via `Decimal(str(round(distance_meters / 1000, 2)))`.
- **Idempotent Activity Insert (`save_activity`):**
  - Always use `ConditionExpression='attribute_not_exists(activity_id)'` on the canonical `ACTIVITY` item first.
  - Catch `botocore.exceptions.ClientError` where `e.response['Error']['Code'] == 'ConditionalCheckFailedException'` and return `False` **before** writing `CLUB_ACTIVITY` projections or incrementing `CLUB_SUMMARY` / `ATHLETE_SUMMARY`.
  - Return `True` when newly inserted.
- **Scalable 3-Tier Read Path (`api/services.py`):**
  1. **Tier 1 (Unfiltered `GET /` or `?club=<id>` without `START_DATE`/`ACT_TYPE_FILTER`/`ACT_TITLE_FILTER`):** `O(1)` `get_club_summary` (`GetItem`) + `query_athlete_stats_by_club` (`Query`) + `query_activities_by_club(..., limit=LAST_ACT)` (`Query`, `ScanIndexForward=False`).
  2. **Tier 2 (Dynamic filters active or indexed items missing summaries):** `query_activities_by_club` on `club_date_index` (applying `Key("gsi_sk").gte(start_date_utc)` when `START_DATE` is set).
  3. **Tier 3 (Legacy fallback if `club_date_index` raises `ValidationException`/`ResourceNotFoundException`):** `get_all_activities(projected=True)` using `ProjectionExpression` with `#t` aliased to reserved word `type`, and `FilterExpression` excluding projection/summary items.

## 2. Collision-Free Athlete Ranking (`api/services.py`)
- Group athlete statistics by `item.get('athlete_id')` (fallback to `item.get('athlete')` only if `athlete_id` is absent) so two athletes with the same display name never merge on the leaderboard.
- Output each ranked entry as:
  ```json
  {
    "athlete_name": "Daniel Fernandez",
    "currentKm": 123.45,
    "lastIncrement": 10.5
  }
  ```
  where `lastIncrement` is the `distance_km` of that athlete's activity with the highest `start_date`.

## 3. Lambda Function URL Event Parsing (`api/backend_source.py` / `api/http_utils.py`)
Support both AWS Lambda Function URL payload v1.0 and v2.0:
- **HTTP Method:** `event.get('requestContext', {}).get('http', {}).get('method') or event.get('httpMethod', 'GET')`
- **Path:** `event.get('rawPath') or event.get('path', '/')`
- **Query Params:** `event.get('queryStringParameters') or {}`
- **Headers:** Normalize all keys to lowercase: `{k.lower(): v for k, v in (event.get('headers') or {}).items()}`
- **Client IP:** `event.get('requestContext', {}).get('http', {}).get('sourceIp') or event.get('requestContext', {}).get('identity', {}).get('sourceIp', '0.0.0.0')`
- **Body:** `event.get('body') or ''` (decode base64 if `event.get('isBase64Encoded')` is `True`).

## 4. Pytest + Moto Fixture Pattern (`tests/conftest.py`)
- Set dummy AWS credentials via `os.environ` (`AWS_ACCESS_KEY_ID='testing'`, `AWS_SECRET_ACCESS_KEY='testing'`, `AWS_DEFAULT_REGION='eu-north-1'`) **before** importing `api` modules.
- Use `with mock_aws():` (from `moto`) to create both `config.ATHLETES_TABLE_NAME` (`KeySchema=[{'AttributeName': 'athlete_id', 'KeyType': 'HASH'}]`) and `config.ACTIVITIES_TABLE_NAME` (`KeySchema=[{'AttributeName': 'activity_id', 'KeyType': 'HASH'}]`, plus `GlobalSecondaryIndexes` for `club_date_index` on `gsi_pk` [HASH] and `gsi_sk` [RANGE] with `ProjectionType='ALL'`) using `BillingMode='PAY_PER_REQUEST'`.
