"""Tests for the MCP read-only SQL guard."""

import pytest

from mcp_server.sql_guard import UnsafeQueryError, validate_read_only


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM contracts_demo.vendors",
        "WITH totals AS (SELECT COUNT(*) AS n FROM t) SELECT * FROM totals",
        "SHOW TABLES",
        "DESCRIBE contracts_demo.vendor_invoices",
        "SELECT 'DROP' AS harmless, 'delete from t' AS text",
        "SELECT ';' AS punctuation;",
    ],
)
def test_allows_read_only_statements(query: str) -> None:
    assert validate_read_only(query)


def test_strips_comments() -> None:
    assert validate_read_only(
        "/* audit query */ SELECT count(*) -- all rows\nFROM invoices;"
    ) == "SELECT count(*)  \nFROM invoices"


@pytest.mark.parametrize(
    "query",
    [
        "",
        "SELECT 1; SELECT 2",
        "INSERT INTO t VALUES (1)",
        "WITH changed AS (DELETE FROM t) SELECT * FROM changed",
        "SELECT * FROM t /* explanation */ DROP TABLE t",
        "-- harmless-looking prefix\nUPDATE t SET x = 1",
        "SELECT 1; -- hidden separator\n DROP TABLE t",
        "/* unterminated",
    ],
)
def test_rejects_unsafe_statements(query: str) -> None:
    with pytest.raises(UnsafeQueryError):
        validate_read_only(query)
