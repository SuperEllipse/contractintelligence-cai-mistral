"""Load deterministic seed rows into Impala-backed Iceberg tables."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from common.impala import connect, execute, execute_many_insert
from common.sql import split_sql_statements
from seed.generate import INVOICE_COLUMNS, VENDOR_COLUMNS

ROOT = Path(__file__).resolve().parents[1]
DDL_PATH = ROOT / "sql" / "ddl.sql"

DROP_STATEMENTS = (
    "DROP VIEW IF EXISTS contracts_demo.v_invoice_rate_variance",
    "DROP TABLE IF EXISTS contracts_demo.contract_clauses",
    "DROP TABLE IF EXISTS contracts_demo.contract_rate_schedule",
    "DROP TABLE IF EXISTS contracts_demo.contracts",
    "DROP TABLE IF EXISTS contracts_demo.vendor_invoices",
    "DROP TABLE IF EXISTS contracts_demo.vendors",
)


split_sql = split_sql_statements


def _execute_without_database(statements: tuple[str, ...] | list[str]) -> None:
    connection = connect("writer", select_database=False)
    try:
        cursor = connection.cursor()
        try:
            for statement in statements:
                cursor.execute(statement)
        finally:
            cursor.close()
    finally:
        connection.close()


def create_schema(*, reset: bool = False) -> None:
    """Optionally drop existing objects, then run ddl.sql in order."""
    if reset:
        _execute_without_database(DROP_STATEMENTS)
    _execute_without_database(split_sql(DDL_PATH.read_text(encoding="utf-8")))


def clear_contracts() -> None:
    """Delete extracted contract data while preserving invoice seed data."""
    for statement in (
        "DELETE FROM contracts_demo.contract_clauses "
        "WHERE contract_ref IS NOT NULL",
        "DELETE FROM contracts_demo.contract_rate_schedule "
        "WHERE contract_ref IS NOT NULL",
        "DELETE FROM contracts_demo.contracts WHERE contract_ref IS NOT NULL",
    ):
        execute(statement)


def load(data: dict[str, Any], *, reset: bool = False) -> None:
    """Create the schema and idempotently replace vendors and invoices."""
    create_schema(reset=reset)
    if not reset:
        execute(
            "DELETE FROM contracts_demo.vendor_invoices "
            "WHERE invoice_id IS NOT NULL"
        )
        execute(
            "DELETE FROM contracts_demo.vendors WHERE vendor_id IS NOT NULL"
        )
    execute_many_insert(
        "contracts_demo.vendors", VENDOR_COLUMNS, data["vendors"], batch=200
    )
    execute_many_insert(
        "contracts_demo.vendor_invoices",
        INVOICE_COLUMNS,
        data["vendor_invoices"],
        batch=200,
    )
