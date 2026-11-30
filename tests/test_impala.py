from datetime import date, datetime
from decimal import Decimal

import pytest

from common.impala import escape_literal


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("O'Brien", "'O''Brien'"),
        (r"a\b", r"'a\\b'"),
        (None, "NULL"),
        (Decimal("12.340"), "12.340"),
        (date(2026, 11, 30), "'2026-11-30'"),
        (
            datetime(2026, 11, 30, 12, 34, 56, 123456),
            "'2026-11-30 12:34:56.123456'",
        ),
    ],
)
def test_escape_literal(value: object, expected: str) -> None:
    assert escape_literal(value) == expected


def test_escape_literal_rejects_unsupported_values() -> None:
    with pytest.raises(TypeError):
        escape_literal(object())


def test_escape_literal_rejects_non_finite_decimal() -> None:
    with pytest.raises(ValueError):
        escape_literal(Decimal("NaN"))
