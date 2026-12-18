"""Validate normalized facts before SQL Server can round or truncate them."""
from datetime import date
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

CONTRACTS = json.loads(Path(__file__).with_name("contracts.json").read_text())
LIMITS = {"smallint": 15, "int": 31, "bigint": 63}


class Invalid(ValueError):
    """A fixed diagnostic code, never the offending value."""


def normalize(value, spec):
    if value is None and spec.endswith("?"):
        return None
    typ = spec.rstrip("?")
    if value is None or (isinstance(value, str) and not value.strip() and not spec.endswith("?")):
        raise Invalid("required_field")
    if typ in LIMITS:
        bound = 1 << LIMITS[typ]
        if type(value) is not int or not -bound <= value < bound:
            raise Invalid("invalid_integer")
    elif typ == "bit":
        if type(value) is not bool:
            raise Invalid("invalid_bit")
    elif typ == "date":
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise Invalid("invalid_date")
        except (ValueError, TypeError):
            raise Invalid("invalid_date") from None
    elif typ.startswith("decimal"):
        try:
            if not isinstance(value, (Decimal, str, int)) or isinstance(value, bool):
                raise Invalid("invalid_number")
            number = Decimal(value)
        except InvalidOperation:
            raise Invalid("invalid_number") from None
        scale = int(typ.split(",")[1][:-1])
        if not number.is_finite() or number.adjusted() >= 38-scale or number.as_tuple().exponent < -scale:
            raise Invalid("decimal_overflow")
        return format(number, "f")
    else:
        width = int(re.search(r"\d+", typ)[0])
        if not isinstance(value, str) or len(value.encode("utf-16-le")) > 2*width:
            raise Invalid("invalid_text")
        if not typ.startswith("nvarchar") and not value.isascii():
            raise Invalid("non_ascii_code")
    return value


def validate(target, fact):
    fields = CONTRACTS[target]
    if not isinstance(fact, dict) or fact.keys() - fields.keys():
        raise Invalid("unknown_field")
    row = {key: normalize(fact.get(key), spec) for key, spec in fields.items()}
    if target == "series_observation" and (row["amount"] is None) == (row["missing_reason"] is None):
        raise Invalid("missing_value_flag")
    return row
