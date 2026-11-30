"""Live verification of the generated SQL path against Impala."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.impala import query  # noqa: E402
from scripts.run_sql_file import run_sql_file  # noqa: E402
from seed.generate import generate  # noqa: E402

SQL_DIR = ROOT / "sql"
EXPECTED_PATH = ROOT / "seed" / "expected_answers.json"
CONTRACT_REF = "MDS-MSA-2024-017"


@dataclass(frozen=True)
class Check:
    """One verification result shown in the final table."""

    name: str
    passed: bool
    detail: str


def _value(row: dict[str, Any], name: str) -> Any:
    return {key.lower(): value for key, value in row.items()}[name.lower()]


def _contract_counts() -> tuple[int, int, int]:
    statements = (
        "SELECT COUNT(*) AS row_count FROM contracts_demo.contracts",
        "SELECT COUNT(*) AS row_count "
        "FROM contracts_demo.contract_rate_schedule",
        "SELECT COUNT(*) AS row_count FROM contracts_demo.contract_clauses",
    )
    counts = []
    for statement in statements:
        rows = query(statement, role="writer")
        counts.append(int(_value(rows[0], "row_count")))
    return tuple(counts)  # type: ignore[return-value]


def _add_check(
    checks: list[Check], name: str, actual: Any, expected: Any
) -> None:
    checks.append(
        Check(
            name,
            actual == expected,
            f"actual={actual}; expected={expected}",
        )
    )


def _variance_groups() -> dict[tuple[str, str], Decimal]:
    rows = query(
        """
        SELECT variance_status, service_code, SUM(variance_amount) AS amount
        FROM contracts_demo.v_invoice_rate_variance
        WHERE contract_ref = %s AND variance_amount > 0
        GROUP BY variance_status, service_code
        """,
        (CONTRACT_REF,),
        role="writer",
    )
    return {
        (
            str(_value(row, "variance_status")),
            str(_value(row, "service_code")),
        ): Decimal(str(_value(row, "amount")))
        for row in rows
    }


def _expected_groups(expected: dict[str, Any]) -> dict[tuple[str, str], Decimal]:
    groups: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for pattern in expected["patterns"].values():
        groups[(pattern["variance_status"], pattern["service_code"])] += Decimal(
            pattern["amount"]
        )
    return dict(groups)


def _verify_variances(checks: list[Check]) -> None:
    expected = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    expected_groups = _expected_groups(expected)
    actual_groups = _variance_groups()

    _add_check(
        checks,
        "variance group keys",
        sorted(actual_groups),
        sorted(expected_groups),
    )
    for key, amount in expected_groups.items():
        _add_check(
            checks,
            f"{key[0]} / {key[1]}",
            actual_groups.get(key),
            amount,
        )

    actual_status: dict[str, Decimal] = defaultdict(Decimal)
    expected_status: dict[str, Decimal] = defaultdict(Decimal)
    for (status, _), amount in actual_groups.items():
        actual_status[status] += amount
    for (status, _), amount in expected_groups.items():
        expected_status[status] += amount
    for status, amount in expected_status.items():
        _add_check(checks, f"{status} total", actual_status.get(status), amount)
    _add_check(
        checks,
        "Meridian total",
        sum(actual_groups.values(), Decimal()),
        Decimal(expected["overall_total"]),
    )

    control_rows = query(
        """
        SELECT COUNT(*) AS row_count
        FROM contracts_demo.v_invoice_rate_variance
        WHERE vendor_id IN ('V002', 'V003') AND variance_amount > 0
        """,
        role="writer",
    )
    _add_check(
        checks,
        "control vendors V002/V003 positive variances",
        int(_value(control_rows[0], "row_count")),
        0,
    )


def _print_table(checks: list[Check]) -> None:
    name_width = max(len("CHECK"), *(len(check.name) for check in checks))
    status_width = len("STATUS")
    print()
    print(f"{'CHECK':<{name_width}}  {'STATUS':<{status_width}}  DETAIL")
    print(f"{'-' * name_width}  {'-' * status_width}  {'-' * 6}")
    for check in checks:
        status = "PASS" if check.passed else "FAIL"
        print(f"{check.name:<{name_width}}  {status:<{status_width}}  {check.detail}")


def main() -> int:
    checks: list[Check] = []
    data = generate()
    clause_count = sum(
        row[0] == CONTRACT_REF for row in data["contract_clauses"]
    )

    try:
        run_sql_file(SQL_DIR / "clear_contracts.sql")
        checks.append(Check("initial clear SQL", True, "completed"))
        _add_check(checks, "counts after initial clear", _contract_counts(), (0, 0, 0))

        run_sql_file(SQL_DIR / "sample_contract_meridian.sql")
        checks.append(Check("Meridian sample SQL", True, "completed"))
        _add_check(
            checks,
            "counts after sample load",
            _contract_counts(),
            (1, 9, clause_count),
        )
        _verify_variances(checks)
    except Exception as exc:
        checks.append(Check("verification sequence", False, str(exc)))
    finally:
        try:
            run_sql_file(SQL_DIR / "clear_contracts.sql")
            checks.append(Check("final clear SQL", True, "completed"))
            _add_check(
                checks,
                "counts after final clear",
                _contract_counts(),
                (0, 0, 0),
            )
        except Exception as exc:
            checks.append(Check("final cleanup", False, str(exc)))

    _print_table(checks)
    return 0 if all(check.passed for check in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
