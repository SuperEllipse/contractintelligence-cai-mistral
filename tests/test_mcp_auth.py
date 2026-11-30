"""Offline authentication and protocol tests for the MCP server."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from common.config import ConfigurationError
from mcp_server import server

API_KEY = "a" * 32
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1.0"},
    },
}


def _payload(response: Any) -> dict[str, Any]:
    if response.headers["content-type"].startswith("application/json"):
        return response.json()
    data_lines = [
        line[6:] for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert data_lines
    return json.loads(data_lines[-1])


def test_no_key_is_unauthorized() -> None:
    with TestClient(server.create_app(API_KEY)) as client:
        response = client.post("/mcp", headers=MCP_HEADERS, json=INITIALIZE)
    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}


def test_wrong_key_is_unauthorized() -> None:
    with TestClient(server.create_app(API_KEY)) as client:
        response = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "Authorization": f"Bearer {'b' * 32}"},
            json=INITIALIZE,
        )
    assert response.status_code == 401


def test_bearer_key_initializes_mcp() -> None:
    with TestClient(server.create_app(API_KEY)) as client:
        response = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "Authorization": f"Bearer {API_KEY}"},
            json=INITIALIZE,
        )
    assert response.status_code == 200
    assert _payload(response)["result"]["serverInfo"]["name"] == "cloudera-iceberg"


def test_x_api_key_works_and_query_tool_uses_mocked_impala(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        server,
        "_run_query",
        lambda sql, maximum_rows: (["count"], [[340]], False),
    )
    request = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "execute_query",
            "arguments": {"query": "SELECT COUNT(*) FROM vendor_invoices"},
        },
    }
    with TestClient(server.create_app(API_KEY)) as client:
        response = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "X-API-Key": API_KEY},
            json=request,
        )
    assert response.status_code == 200
    result = _payload(response)["result"]
    structured = result.get("structuredContent")
    if structured is not None:
        assert structured["rows"] == [[340]]
    else:
        assert '"340"' not in result["content"][0]["text"]
        assert "340" in result["content"][0]["text"]


def test_health_is_public() -> None:
    with TestClient(server.create_app(API_KEY)) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_short_key_refuses_app_creation() -> None:
    with pytest.raises(ConfigurationError, match="at least 32"):
        server.create_app("too-short")


def test_application_launcher_does_not_require_dunder_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[list[str], bool]] = []

    def fake_run(command: list[str], *, check: bool) -> None:
        calls.append((command, check))

    monkeypatch.setattr(subprocess, "run", fake_run)
    launcher = Path("/home/cdsw/mcp_server/start_mcp.py")
    exec(compile(launcher.read_text(), str(launcher), "exec"), {"__name__": "__main__"})

    assert calls == [
        ([sys.executable, "/home/cdsw/mcp_server/server.py"], True)
    ]
