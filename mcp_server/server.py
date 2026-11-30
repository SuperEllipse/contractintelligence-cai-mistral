"""Authenticated Streamable HTTP MCP server for governed Iceberg data."""

from __future__ import annotations

import hmac
import logging
import os
import re
import sys
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from common.config import ConfigurationError, get_settings, settings_for
from common.impala import connect
from mcp_server.sql_guard import validate_read_only

LOGGER = logging.getLogger(__name__)
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

OBJECT_DESCRIPTIONS = {
    "vendors": "Vendor master data for the three oilfield service suppliers.",
    "vendor_invoices": "Vendor invoice line items, including billed rates and amounts.",
    "contracts": "Confirmed contract headers extracted from uploaded PDFs.",
    "contract_rate_schedule": "Contract rates by service code and effective period.",
    "contract_clauses": "Verbatim contract clauses used to explain compliance findings.",
    "v_invoice_rate_variance": "Invoice lines compared with applicable contract rates.",
}


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _run_query(sql: str, maximum_rows: int) -> tuple[list[str], list[list[Any]], bool]:
    connection = connect("reader")
    cursor = connection.cursor()
    try:
        cursor.execute(sql)
        columns = [item[0] for item in cursor.description or ()]
        fetched = cursor.fetchmany(maximum_rows + 1)
        truncated = len(fetched) > maximum_rows
        rows = fetched[:maximum_rows]
        return columns, [_json_safe(list(row)) for row in rows], truncated
    finally:
        try:
            cursor.close()
        finally:
            connection.close()


def get_schema() -> dict[str, Any]:
    """List contracts_demo tables and views with their columns and purpose."""
    started = time.monotonic()
    settings = get_settings()
    database = settings.impala_database
    if not _IDENTIFIER.fullmatch(database):
        raise ConfigurationError("IMPALA_DATABASE must be an SQL identifier")

    _, object_rows, _ = _run_query(f"SHOW TABLES IN `{database}`", 100)
    objects: list[dict[str, Any]] = []
    for row in object_rows:
        if not row:
            continue
        name = str(row[-1])
        if not _IDENTIFIER.fullmatch(name):
            LOGGER.warning("Skipping unexpected Impala object name")
            continue
        columns, rows, _ = _run_query(
            f"DESCRIBE `{database}`.`{name}`", 1000
        )
        objects.append(
            {
                "name": name,
                "description": OBJECT_DESCRIPTIONS.get(
                    name, "Iceberg object in the configured contracts database."
                ),
                "describe_columns": columns,
                "columns": rows,
            }
        )
    LOGGER.info(
        "tool=get_schema objects=%d duration_ms=%d",
        len(objects),
        round((time.monotonic() - started) * 1000),
    )
    return {"database": database, "objects": objects}


def execute_query(query: str) -> dict[str, Any]:
    """Run one read-only Impala query and return bounded, JSON-safe results."""
    started = time.monotonic()
    cleaned = validate_read_only(query)
    maximum_rows = get_settings().mcp_max_rows
    columns, rows, truncated = _run_query(cleaned, maximum_rows)
    LOGGER.info(
        "tool=execute_query sql=%s rows=%d truncated=%s duration_ms=%d",
        cleaned[:500].replace("\n", " "),
        len(rows),
        truncated,
        round((time.monotonic() - started) * 1000),
    )
    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
    }


class BearerAuthMiddleware:
    """Pure-ASGI static bearer/API-key authentication."""

    def __init__(self, app: ASGIApp, api_key: str) -> None:
        if len(api_key) < 32:
            raise ConfigurationError("MCP_API_KEY must be at least 32 characters")
        self.app = app
        self.api_key = api_key

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        if scope.get("path") == "/healthz":
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        authorization = headers.get("authorization", "")
        supplied = (
            authorization[7:]
            if authorization.lower().startswith("bearer ")
            else headers.get("x-api-key", "")
        )
        if not supplied or not hmac.compare_digest(supplied, self.api_key):
            response = JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


async def _healthz(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def create_app(api_key: str) -> ASGIApp:
    """Create the authenticated Starlette application and preserve MCP lifespan."""
    mcp_server = FastMCP(
        "cloudera-iceberg",
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )
    mcp_server.tool()(get_schema)
    mcp_server.tool()(execute_query)
    mcp_app = mcp_server.streamable_http_app()
    starlette_app = Starlette(
        routes=[
            Route("/healthz", _healthz, methods=["GET"]),
            Mount("/", app=mcp_app),
        ],
        lifespan=mcp_app.router.lifespan_context,
    )
    return BearerAuthMiddleware(starlette_app, api_key)


def main() -> None:
    settings = settings_for("mcp")
    app = create_app(settings.mcp_api_key or "")
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ["CDSW_APP_PORT"]),
        proxy_headers=True,
    )


if __name__ == "__main__":
    main()
"""FastMCP server implemented in step 2."""
