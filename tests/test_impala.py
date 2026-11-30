from datetime import date, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest

from common import impala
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


def test_connect_can_skip_default_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IMPALA_HOST", "impala.example")
    monkeypatch.setenv("IMPALA_READER_USER", "reader")
    monkeypatch.setenv("IMPALA_READER_PASSWORD", "secret")
    connect = Mock(return_value=object())
    monkeypatch.setattr(impala, "impala_connect", connect)

    impala.connect("reader", select_database=False)

    assert "database" not in connect.call_args.kwargs


def test_query_preserves_cursor_error_when_connection_close_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = Mock()
    connection.cursor.side_effect = RuntimeError("authentication failed")
    connection.close.side_effect = AttributeError("transport is not initialized")
    connect = Mock(return_value=connection)
    monkeypatch.setattr(impala, "connect", connect)

    with pytest.raises(RuntimeError, match="authentication failed"):
        impala.query("SELECT 1", select_database=False)

    connect.assert_called_once_with("reader", select_database=False)
    connection.close.assert_called_once()
