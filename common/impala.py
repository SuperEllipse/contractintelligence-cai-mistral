"""Small, safe Impala DB-API helpers."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterator, Literal

from impala.dbapi import connect as impala_connect

from common.config import ConfigurationError, get_settings

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TABLE_NAME = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?$"
)


def connect(
    role: Literal["reader", "writer"],
    *,
    select_database: bool = True,
):
    """Open an authenticated HTTPS connection to Impala."""
    settings = get_settings()
    user = (
        settings.impala_reader_user
        if role == "reader"
        else settings.impala_writer_user
    )
    password = (
        settings.impala_reader_password
        if role == "reader"
        else settings.impala_writer_password
    )
    missing = []
    if not settings.impala_host:
        missing.append("IMPALA_HOST")
    if not user:
        missing.append(f"IMPALA_{role.upper()}_USER")
    if not password:
        missing.append(f"IMPALA_{role.upper()}_PASSWORD")
    if missing:
        raise ConfigurationError(
            f"Missing required environment variables for Impala {role}: "
            + ", ".join(missing)
        )
    kwargs: dict[str, Any] = {
        "host": settings.impala_host,
        "port": settings.impala_port,
        "use_ssl": True,
        "use_http_transport": True,
        "http_path": settings.impala_http_path,
        "auth_mechanism": "LDAP",
        "user": user,
        "password": password,
    }
    if select_database:
        kwargs["database"] = settings.impala_database
    return impala_connect(**kwargs)


@contextmanager
def _preserving_close(resource: Any) -> Iterator[Any]:
    """Close a DB-API resource without masking an active operation error."""
    try:
        yield resource
    except BaseException:
        try:
            resource.close()
        except Exception:
            pass
        raise
    else:
        resource.close()


def query(
    sql: str,
    params: Sequence[Any] | Mapping[str, Any] | None = None,
    *,
    role: Literal["reader", "writer"] = "reader",
    select_database: bool = True,
) -> list[dict[str, Any]]:
    """Execute a query and return rows keyed by column name."""
    with _preserving_close(
        connect(role, select_database=select_database)
    ) as connection:
        with _preserving_close(connection.cursor()) as cursor:
            cursor.execute(sql, params) if params is not None else cursor.execute(sql)
            columns = [item[0] for item in cursor.description or ()]
            return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def execute(
    sql: str,
    params: Sequence[Any] | Mapping[str, Any] | None = None,
    *,
    role: Literal["reader", "writer"] = "writer",
) -> None:
    """Execute a statement and close its connection."""
    with _preserving_close(connect(role)) as connection:
        with _preserving_close(connection.cursor()) as cursor:
            cursor.execute(sql, params) if params is not None else cursor.execute(sql)


def escape_literal(value: Any) -> str:
    """Render a Python scalar as a safe Impala SQL literal."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        text = value.isoformat(sep=" ", timespec="microseconds")
        return f"'{text}'"
    if isinstance(value, date):
        return f"'{value.isoformat()}'"
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-finite Decimal cannot be an SQL literal")
        return format(value, "f")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite float cannot be an SQL literal")
        return repr(value)
    if isinstance(value, str):
        return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"
    raise TypeError(f"unsupported SQL literal type: {type(value).__name__}")


def execute_many_insert(
    table: str,
    columns: Sequence[str],
    rows: Iterable[Sequence[Any]],
    batch: int = 500,
) -> None:
    """Insert rows in bounded VALUES batches with validated identifiers."""
    if not _TABLE_NAME.fullmatch(table):
        raise ValueError(f"invalid table name: {table!r}")
    if not columns or any(not _IDENTIFIER.fullmatch(column) for column in columns):
        raise ValueError("columns must be non-empty SQL identifiers")
    if batch <= 0:
        raise ValueError("batch must be greater than zero")

    pending: list[Sequence[Any]] = []
    for row in rows:
        if len(row) != len(columns):
            raise ValueError("row length does not match columns")
        pending.append(row)
        if len(pending) == batch:
            _insert_batch(table, columns, pending)
            pending = []
    if pending:
        _insert_batch(table, columns, pending)


def _insert_batch(
    table: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]
) -> None:
    rendered_rows = ",\n".join(
        "(" + ", ".join(escape_literal(value) for value in row) + ")" for row in rows
    )
    column_sql = ", ".join(columns)
    execute(f"INSERT INTO {table} ({column_sql}) VALUES\n{rendered_rows}")
