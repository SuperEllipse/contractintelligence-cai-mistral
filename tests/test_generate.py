from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from seed.generate import INVOICE_DATE_CAP, generate
from seed.load import split_sql
from seed.main import EXPECTED_PATH, SQL_DIR, write_artifacts
from seed.make_pdfs import make_pdfs

ROOT = Path(__file__).resolve().parents[1]


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(type(value).__name__)


def _digest(data: dict[str, Any]) -> str:
    payload = json.dumps(
        data, default=_json_default, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _positive_variances(data: dict[str, Any]) -> Counter[tuple[str, str]]:
    rates = {
        (row[0], row[1], row[5], row[6]): row[4]
        for row in data["contract_rate_schedule"]
    }
    totals: Counter[tuple[str, str]] = Counter()
    for row in data["vendor_invoices"]:
        contract_ref, on_date, code = row[3], row[4], row[5]
        billed_rate, quantity, line_amount = row[9], row[7], row[10]
        agreed = next(
            (
                rate
                for (ref, service, start, end), rate in rates.items()
                if ref == contract_ref
                and service == code
                and start <= on_date <= end
            ),
            None,
        )
        if agreed is None:
            if contract_ref == "MDS-MSA-2024-017":
                totals[("NOT_IN_RATE_SCHEDULE", code)] += line_amount
        elif billed_rate > agreed:
            totals[("ABOVE_CONTRACT_RATE", code)] += (
                billed_rate - agreed
            ) * quantity
    return totals


def test_planted_totals() -> None:
    totals = _positive_variances(generate())
    assert totals[("ABOVE_CONTRACT_RATE", "DR-OPS")] == Decimal("151200")
    assert totals[("ABOVE_CONTRACT_RATE", "DR-STBY")] == Decimal("75600")
    assert totals[("NOT_IN_RATE_SCHEDULE", "FUEL-SUR")] == Decimal("37500")
    assert sum(totals.values()) == Decimal("264300")


def test_invoice_counts_and_contract_references() -> None:
    data = generate()
    vendor_contract = {
        contract[1]: contract[0] for contract in data["contracts"]
    }
    invoices = {
        vendor: {
            row[0] for row in data["vendor_invoices"] if row[2] == vendor
        }
        for vendor in vendor_contract
    }
    assert {vendor: len(ids) for vendor, ids in invoices.items()} == {
        "V001": 24,
        "V002": 24,
        "V003": 23,
    }
    assert all(
        row[3] == vendor_contract[row[2]] for row in data["vendor_invoices"]
    )
    assert max(row[4] for row in data["vendor_invoices"]) == date(2026, 11, 15)
    assert max(row[4] for row in data["vendor_invoices"]) <= INVOICE_DATE_CAP
    assert not any(
        row[0] == "INV-V003-2026-12" for row in data["vendor_invoices"]
    )


def test_control_vendors_are_billed_at_schedule_rates() -> None:
    data = generate()
    totals = _positive_variances(data)
    assert all(
        key[1] in {"DR-OPS", "DR-STBY", "FUEL-SUR"} for key in totals
    )


def test_meridian_rate_rows_reference_finding_clauses() -> None:
    rates = [
        row
        for row in generate()["contract_rate_schedule"]
        if row[0] == "MDS-MSA-2024-017"
    ]
    assert {row[7] for row in rates if row[1] == "DR-OPS"} == {
        "7.3 Escalation"
    }
    assert {row[7] for row in rates if row[1] == "DR-STBY"} == {
        "8.4 Standby"
    }


def test_generation_is_deterministic() -> None:
    assert _digest(generate()) == _digest(generate())


def test_expected_answers_structure_and_committed_copy() -> None:
    expected = generate()["expected_answers"]
    assert expected["overall_total"] == "264300.00"
    assert set(expected["patterns"]) == {"P1", "P2", "P3"}
    assert [expected["patterns"][key]["amount"] for key in ("P1", "P2", "P3")] == [
        "151200.00",
        "75600.00",
        "37500.00",
    ]
    assert json.loads(EXPECTED_PATH.read_text()) == expected


def test_seed_sql_has_same_row_counts_as_generator() -> None:
    data = generate()
    statements = split_sql((SQL_DIR / "seed_data.sql").read_text())

    def count_rows(table: str) -> int:
        return sum(
            sum(1 for line in statement.splitlines() if line.startswith("("))
            for statement in statements
            if statement.startswith(f"INSERT INTO {table} ")
        )

    assert count_rows("contracts_demo.vendors") == len(data["vendors"])
    assert count_rows("contracts_demo.vendor_invoices") == len(
        data["vendor_invoices"]
    )


def test_meridian_sql_deletes_before_inserting() -> None:
    statements = split_sql(
        (SQL_DIR / "sample_contract_meridian.sql").read_text()
    )
    assert [statement.splitlines()[0] for statement in statements[:4]] == [
        "DELETE FROM contracts_demo.contract_clauses "
        "WHERE contract_ref = 'MDS-MSA-2024-017'",
        "DELETE FROM contracts_demo.contract_rate_schedule "
        "WHERE contract_ref = 'MDS-MSA-2024-017'",
        "DELETE FROM contracts_demo.contracts "
        "WHERE contract_ref = 'MDS-MSA-2024-017'",
        "INSERT INTO contracts_demo.contracts "
        "(contract_ref, vendor_id, vendor_name, contract_type, start_date, "
        "end_date, currency, ceiling_value, payment_terms_days, "
        "source_pdf_path, extracted_at, extraction_model) VALUES",
    ]


def test_generated_artifacts_are_up_to_date() -> None:
    paths = [
        EXPECTED_PATH,
        SQL_DIR / "seed_data.sql",
        SQL_DIR / "sample_contract_meridian.sql",
        SQL_DIR / "clear_contracts.sql",
        SQL_DIR / "drop_all.sql",
        SQL_DIR / "checks.sql",
        ROOT / "sample_contracts" / "MDS-MSA-2024-017.pdf",
        ROOT / "sample_contracts" / "HSI-SA-2024-031.pdf",
        ROOT / "sample_contracts" / "CML-FA-2025-004.pdf",
    ]
    before = {path: path.read_bytes() for path in paths}
    data = generate()
    write_artifacts(data)
    make_pdfs(data)
    assert {path: path.read_bytes() for path in paths} == before


def test_three_seven_page_contract_pdfs_exist() -> None:
    pdfs = sorted((ROOT / "sample_contracts").glob("*.pdf"))
    assert len(pdfs) == 3
    for pdf in pdfs:
        assert len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes())) == 7
