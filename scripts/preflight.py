"""Run every live demo check and print one PASS/FAIL summary table."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import get_settings  # noqa: E402


@dataclass(frozen=True)
class Result:
    check: str
    passed: bool
    detail: str


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    useful = [
        line
        for line in lines
        if not line.startswith("make[") and not line.startswith("make:")
    ]
    if useful:
        return useful[-1]
    return lines[-1] if lines else "completed"


def _command(check: str, command: list[str]) -> Result:
    completed = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    output = "\n".join(
        part for part in (completed.stdout, completed.stderr) if part
    )
    return Result(
        check,
        completed.returncode == 0,
        _last_line(output),
    )


def _replace_path(url: str, path: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _get(check: str, url: str, expected: int = 200) -> Result:
    try:
        response = httpx.get(url, timeout=30, follow_redirects=False)
        passed = response.status_code == expected
        detail = f"HTTP {response.status_code}; expected {expected}"
    except Exception as exc:
        passed = False
        detail = f"{type(exc).__name__}: {exc}"
    return Result(check, passed, detail)


def _print_table(results: list[Result]) -> None:
    width = max(len("CHECK"), *(len(result.check) for result in results))
    print(f"{'CHECK':<{width}}  STATUS  DETAIL")
    print(f"{'-' * width}  ------  ------")
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        print(f"{result.check:<{width}}  {status:<6}  {result.detail}")


def main() -> int:
    settings = get_settings()
    results = [
        _command("make check", ["make", "--no-print-directory", "check"]),
        _command(
            "make verify-sql",
            ["make", "--no-print-directory", "verify-sql"],
        ),
        _command(
            "agent tables smoke",
            [sys.executable, "agent/smoke_test.py", "--tables-only"],
        ),
    ]

    if settings.mcp_public_url:
        mcp_parts = urlsplit(settings.mcp_public_url)
        health_path = (
            mcp_parts.path.rstrip("/")[:-4] + "/healthz"
            if mcp_parts.path.rstrip("/").endswith("/mcp")
            else mcp_parts.path.rstrip("/") + "/healthz"
        )
        results.append(
            _get(
                "MCP /healthz",
                _replace_path(settings.mcp_public_url, health_path),
            )
        )
    else:
        results.append(Result("MCP /healthz", False, "MCP_PUBLIC_URL is not set"))

    app_url = os.getenv("APP_PUBLIC_URL")
    if app_url:
        app_parts = urlsplit(app_url)
        base_path = app_parts.path.rstrip("/")
        results.append(
            _get(
                "App /api/health",
                _replace_path(app_url, base_path + "/api/health"),
            )
        )
    else:
        results.append(
            Result("App /api/health", True, "APP_PUBLIC_URL not set (optional)")
        )

    # Demo reset must be the final operation, even if an earlier check failed.
    results.append(
        _command(
            "make demo-reset",
            ["make", "--no-print-directory", "demo-reset"],
        )
    )
    _print_table(results)
    return 0 if all(result.passed for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
