"""
utils.py - Custom JSON encoders and utility functions.
"""
from datetime import datetime, timezone
import json
from decimal import Decimal
from typing import Any


class DecimalEncoder(json.JSONEncoder):
    """
    JSON encoder that converts finite Decimal objects returned by DynamoDB
    to int (if whole number) or float, and non-finite Decimals to None.
    """

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            if not obj.is_finite():
                return None
            if obj % 1 == 0:
                return int(obj)
            return float(obj)
        return super().default(obj)


def normalize_utc_timestamp(raw_value: Any) -> str:
    """
    Normalize an ISO-8601 date or timestamp into canonical UTC (`YYYY-MM-DDTHH:MM:SSZ`).
    Returns an empty string when input is missing or unparseable.
    """
    if raw_value is None:
        return ""
    text = str(raw_value).strip()
    if not text:
        return ""

    if len(text) == 10 and text[4:5] == "-" and text[7:8] == "-":
        try:
            dt = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return ""

    iso_text = f"{text[:-1]}+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(iso_text)
    except ValueError:
        return ""

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
