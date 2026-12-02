import json
from decimal import Decimal
import pytest
from api.utils import DecimalEncoder


def test_decimal_encoder_integers():
    data = {"int_val": Decimal("10.00"), "real_int": Decimal("42")}
    encoded = json.dumps(data, cls=DecimalEncoder)
    assert encoded == '{"int_val": 10, "real_int": 42}'


def test_decimal_encoder_floats():
    data = {"float_val": Decimal("10.55")}
    encoded = json.dumps(data, cls=DecimalEncoder)
    assert encoded == '{"float_val": 10.55}'


def test_decimal_encoder_nested_and_standard_types():
    data = {
        "athlete": "Daniel",
        "distance": Decimal("12.30"),
        "points": Decimal("100.0"),
        "items": [Decimal("1.0"), Decimal("2.5")],
    }
    encoded = json.dumps(data, cls=DecimalEncoder)
    parsed = json.loads(encoded)
    assert parsed["athlete"] == "Daniel"
    assert parsed["distance"] == 12.3
    assert parsed["points"] == 100
    assert parsed["items"] == [1, 2.5]


def test_decimal_encoder_non_finite_values():
    data = {
        "nan": Decimal("NaN"),
        "pos_inf": Decimal("Infinity"),
        "neg_inf": Decimal("-Infinity"),
        "ok": Decimal("4.50"),
    }
    encoded = json.dumps(data, cls=DecimalEncoder)
    assert json.loads(encoded) == {
        "nan": None,
        "pos_inf": None,
        "neg_inf": None,
        "ok": 4.5,
    }


def test_normalize_utc_timestamp():
    from api.utils import normalize_utc_timestamp

    assert normalize_utc_timestamp("2026-10-24T08:00:00") == "2026-10-24T08:00:00Z"
    assert normalize_utc_timestamp("2026-10-24T08:00:00Z") == "2026-10-24T08:00:00Z"
    assert normalize_utc_timestamp("2026-10-24T09:00:00+02:00") == "2026-10-24T07:00:00Z"
    assert normalize_utc_timestamp("2026-10-18T00:30:00+02:00") == "2026-10-17T22:30:00Z"
    assert normalize_utc_timestamp("2026-10-24") == "2026-10-24T00:00:00Z"
    assert normalize_utc_timestamp("") == ""
    assert normalize_utc_timestamp(None) == ""
    assert normalize_utc_timestamp("not-a-date") == ""
