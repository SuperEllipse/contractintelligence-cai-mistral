from __future__ import annotations

import subprocess
from unittest.mock import Mock

from scripts import demo_reset, preflight


def test_demo_reset_clears_counts_and_warms_view(monkeypatch) -> None:
    run_sql = Mock()
    responses = iter(
        [
            [{"row_count": 0}],
            [{"row_count": 0}],
            [{"row_count": 0}],
            [{"row_count": 335}],
        ]
    )
    query = Mock(side_effect=lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(demo_reset, "run_sql_file", run_sql)
    monkeypatch.setattr(demo_reset, "query", query)

    assert demo_reset.reset_demo() == (0, 0, 0)
    assert run_sql.call_count == 1
    assert query.call_count == 4
    assert "v_invoice_rate_variance" in query.call_args.args[0]


def test_preflight_command_reports_failure_detail(monkeypatch) -> None:
    monkeypatch.setattr(
        preflight.subprocess,
        "run",
        Mock(
            return_value=subprocess.CompletedProcess(
                ["make", "check"],
                1,
                stdout="",
                stderr="first line\nuseful failure\n",
            )
        ),
    )

    result = preflight._command("make check", ["make", "check"])

    assert result.passed is False
    assert result.detail == "useful failure"


def test_preflight_url_path_replacement_preserves_proxy_prefix() -> None:
    url = "https://workbench.example/proxy/app/mcp"
    assert preflight._replace_path(url, "/proxy/app/healthz") == (
        "https://workbench.example/proxy/app/healthz"
    )
