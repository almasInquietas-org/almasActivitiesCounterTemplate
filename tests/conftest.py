import dataclasses
import os
import pytest
import boto3
from moto import mock_aws
from api import api_config as config, auth, db, rate_limiter

# Ensure dummy credentials and test env vars are set before any boto3 client or config initializes
_DUMMY_AWS_ENV = {
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SECURITY_TOKEN": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "AWS_DEFAULT_REGION": "eu-north-1",
    "AWS_REGION": "eu-north-1",
    "ATHLETES_TABLE_NAME": "ATHLETES_DEV",
    "ACTIVITIES_TABLE_NAME": "ACTIVITIES_DEV",
    "CORS_ALLOWED_ORIGINS": "*",
}
os.environ.update(_DUMMY_AWS_ENV)


@pytest.fixture(autouse=True)
def reset_global_test_state(monkeypatch):
    """
    Ensure rate limiter and auth tokens are cleared before each test,
    and config values are reset to clean load_config() defaults.
    """
    auth.clear_tokens()
    rate_limiter.clear_history()
    db.reset_dynamodb_resource()

    default_cfg = config.load_config({
        "AWS_REGION": "eu-north-1",
        "ATHLETES_TABLE_NAME": "ATHLETES_DEV",
        "ACTIVITIES_TABLE_NAME": "ACTIVITIES_DEV",
        "CORS_ALLOWED_ORIGINS": "*",
    })

    monkeypatch.setattr(config, "CONFIG", default_cfg)
    for field in dataclasses.fields(config.AppConfig):
        val = getattr(default_cfg, field.name)
        if isinstance(val, tuple):
            val = list(val)
        monkeypatch.setattr(config, field.name, val)


@pytest.fixture
def dynamodb_mock():
    """Provides a mocked DynamoDB resource with ATHLETES and ACTIVITIES tables initialized."""
    db.reset_dynamodb_resource()
    with mock_aws():
        try:
            dynamodb = boto3.resource("dynamodb", region_name="eu-north-1")

            # Create ATHLETES table (PK: athlete_id [String])
            athletes_table = dynamodb.create_table(
                TableName="ATHLETES_DEV",
                KeySchema=[{"AttributeName": "athlete_id", "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": "athlete_id", "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
            athletes_table.wait_until_exists()

            # Create ACTIVITIES table (PK: activity_id [String], GSI: club_date_index)
            activities_table = dynamodb.create_table(
                TableName="ACTIVITIES_DEV",
                KeySchema=[{"AttributeName": "activity_id", "KeyType": "HASH"}],
                AttributeDefinitions=[
                    {"AttributeName": "activity_id", "AttributeType": "S"},
                    {"AttributeName": "gsi_pk", "AttributeType": "S"},
                    {"AttributeName": "gsi_sk", "AttributeType": "S"},
                ],
                GlobalSecondaryIndexes=[
                    {
                        "IndexName": db.CLUB_DATE_INDEX_NAME,
                        "KeySchema": [
                            {"AttributeName": "gsi_pk", "KeyType": "HASH"},
                            {"AttributeName": "gsi_sk", "KeyType": "RANGE"},
                        ],
                        "Projection": {"ProjectionType": "ALL"},
                    }
                ],
                BillingMode="PAY_PER_REQUEST",
            )
            activities_table.wait_until_exists()

            yield dynamodb
        finally:
            db.reset_dynamodb_resource()
