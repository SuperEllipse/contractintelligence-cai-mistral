"""Reset extracted contracts and verify the demo's no-contract state."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.impala import query  # noqa: E402
from scripts.run_sql_file import run_sql_file  # noqa: E402


def _count(table: str) -> int:
    rows = query(
        f"SELECT COUNT(*) AS row_count FROM contracts_demo.{table}",
        role="writer",
    )
    return int(next(iter(rows[0].values())))


def reset_demo() -> tuple[int, int, int]:
    """Clear extracted data, verify 0/0/0, and warm the variance view."""
    run_sql_file(
        ROOT / "sql" / "clear_contracts.sql",
        output=lambda _message: None,
    )
    counts = tuple(
        _count(table)
        for table in (
            "contracts",
            "contract_rate_schedule",
            "contract_clauses",
        )
    )
    if counts != (0, 0, 0):
        raise RuntimeError(
            "contract table reset failed: "
            f"contracts/rates/clauses={counts[0]}/{counts[1]}/{counts[2]}"
        )

    rows: list[dict[str, Any]] = query(
        "SELECT COUNT(*) AS row_count "
        "FROM contracts_demo.v_invoice_rate_variance",
        role="writer",
    )
    if not rows:
        raise RuntimeError("warehouse warm-up query returned no result")
    return counts


def main() -> int:
    try:
        reset_demo()
    except Exception as exc:
        print(f"Demo reset failed: {exc}", file=sys.stderr)
        return 1
    print("Demo ready: no contract on file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
