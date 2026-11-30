"""Deterministic synthetic contract and invoice data."""

from __future__ import annotations

import random
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

VENDOR_COLUMNS = ("vendor_id", "vendor_name", "category", "country")
INVOICE_COLUMNS = (
    "invoice_id",
    "line_no",
    "vendor_id",
    "contract_ref",
    "invoice_date",
    "service_code",
    "description",
    "quantity",
    "unit",
    "unit_rate_billed",
    "line_amount",
    "currency",
)
CONTRACT_COLUMNS = (
    "contract_ref",
    "vendor_id",
    "vendor_name",
    "contract_type",
    "start_date",
    "end_date",
    "currency",
    "ceiling_value",
    "payment_terms_days",
)
RATE_COLUMNS = (
    "contract_ref",
    "service_code",
    "description",
    "unit",
    "agreed_rate",
    "valid_from",
    "valid_to",
    "clause_ref",
)
CLAUSE_COLUMNS = (
    "contract_ref",
    "clause_ref",
    "clause_type",
    "page",
    "clause_text",
)

INVOICE_DATE_CAP = date(2026, 11, 30)

VENDORS = [
    ("V001", "Meridian Drilling Services", "Drilling contractor", "United States"),
    ("V002", "Halden Subsea Inspection", "Subsea inspection", "Norway"),
    ("V003", "Coastline Marine Logistics", "Supply vessels", "United Kingdom"),
]

CONTRACTS = [
    (
        "MDS-MSA-2024-017",
        "V001",
        "Meridian Drilling Services",
        "Master Services Agreement",
        date(2024, 7, 1),
        date(2026, 6, 30),
        "USD",
        Decimal("25000000.00"),
        30,
    ),
    (
        "HSI-SA-2024-031",
        "V002",
        "Halden Subsea Inspection",
        "Subsea Services Agreement",
        date(2024, 9, 1),
        date(2026, 8, 31),
        "USD",
        Decimal("12000000.00"),
        30,
    ),
    (
        "CML-FA-2025-004",
        "V003",
        "Coastline Marine Logistics",
        "Framework Agreement",
        date(2025, 1, 1),
        date(2026, 12, 31),
        "USD",
        Decimal("18000000.00"),
        30,
    ),
]

_SERVICES = {
    "MDS-MSA-2024-017": [
        ("DR-OPS", "Rig operating day rate", "day", Decimal("36000.00")),
        ("DR-STBY", "Rig standby rate", "day", Decimal("28800.00")),
        ("CRW-OT", "Crew overtime", "hour", Decimal("185.00")),
        ("MUD-LOG", "Mud logging", "day", Decimal("2400.00")),
    ],
    "HSI-SA-2024-031": [
        ("ROV-SURV", "ROV survey spread", "day", Decimal("18500.00")),
        ("DIV-TEAM", "Saturation diving team", "day", Decimal("22500.00")),
        ("SONAR", "Multibeam sonar survey", "day", Decimal("7800.00")),
        ("ENG-REP", "Offshore inspection engineer", "day", Decimal("1950.00")),
        ("DATA-PKG", "Inspection data package", "lump sum", Decimal("12000.00")),
    ],
    "CML-FA-2025-004": [
        ("PSV-DAY", "Platform supply vessel", "day", Decimal("32000.00")),
        ("AHTS-DAY", "Anchor handling vessel", "day", Decimal("41500.00")),
        ("PORT-CALL", "Port call service", "call", Decimal("6500.00")),
        ("DECK-CARGO", "Deck cargo handling", "tonne", Decimal("145.00")),
        ("FUEL-M3", "Marine fuel supplied", "m3", Decimal("810.00")),
    ],
}


def _rates() -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    for contract in CONTRACTS:
        ref, _, _, _, start, end, *_ = contract
        second_start = date(start.year + 1, start.month, start.day)
        first_end = second_start - timedelta(days=1)
        for code, description, unit, year_one in _SERVICES[ref]:
            first_clause = "7 Rates"
            second_clause = "7.3 Escalation"
            if ref == "MDS-MSA-2024-017" and code == "DR-OPS":
                first_clause = second_clause = "7.3 Escalation"
            elif ref == "MDS-MSA-2024-017" and code == "DR-STBY":
                first_clause = second_clause = "8.4 Standby"
            rows.append(
                (
                    ref,
                    code,
                    description,
                    unit,
                    year_one,
                    start,
                    first_end,
                    first_clause,
                )
            )
            rows.append(
                (
                    ref,
                    code,
                    description,
                    unit,
                    (year_one * Decimal("1.05")).quantize(Decimal("0.01")),
                    second_start,
                    end,
                    second_clause,
                )
            )
    # Mobilization is fixed for the whole Meridian term, not escalated.
    rows.append(
        (
            "MDS-MSA-2024-017",
            "DR-MOB",
            "Mobilization",
            "lump sum",
            Decimal("450000.00"),
            date(2024, 7, 1),
            date(2026, 6, 30),
            "7 Rates",
        )
    )
    return rows


def _clauses() -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    for ref, _, vendor, *_ in CONTRACTS:
        rows.extend(
            [
                (
                    ref,
                    "1 Definitions",
                    "definitions",
                    2,
                    f'"Services" means the work performed by {vendor} under an '
                    'authorized call-off. "Operator" means Northwind Energy Upstream Ltd.',
                ),
                (
                    ref,
                    "5 Term",
                    "term",
                    3,
                    "This Agreement remains in force for the stated two-year term unless "
                    "terminated earlier in accordance with its provisions.",
                ),
                (
                    ref,
                    "7 Rates",
                    "rates",
                    4,
                    "Compensation is limited to the rates in Schedule B. Rates include "
                    "all overhead and profit unless Schedule B expressly states otherwise.",
                ),
                (
                    ref,
                    "7.3 Escalation",
                    "escalation",
                    4,
                    "Year 2 rates apply only from the first anniversary of the Start "
                    "Date. No escalated rate may be invoiced before that effective date.",
                ),
                (
                    ref,
                    "8.2 Invoicing",
                    "invoicing",
                    5,
                    "Only services and rates listed in Schedule B may be charged. Any "
                    "other charge requires a Change Order signed by Operator.",
                ),
                (
                    ref,
                    "8.4 Standby",
                    "standby",
                    5,
                    "Standby days must be billed at the applicable Standby Rate in "
                    "Schedule B and must not be billed at an operating rate.",
                ),
                (
                    ref,
                    "12 Audit Rights",
                    "audit_rights",
                    6,
                    "Operator may audit supporting records and recover overpayments "
                    "identified within twenty-four months after the relevant invoice.",
                ),
            ]
        )
    return rows


def _months(start: date, count: int = 24) -> list[date]:
    result = []
    year, month = start.year, start.month
    for _ in range(count):
        invoice_date = date(year, month, min(15, monthrange(year, month)[1]))
        if invoice_date > INVOICE_DATE_CAP:
            break
        result.append(invoice_date)
        month += 1
        if month == 13:
            month, year = 1, year + 1
    return result


def _agreed_rate(
    schedules: list[tuple[Any, ...]], contract_ref: str, code: str, on_date: date
) -> Decimal:
    for row in schedules:
        if row[0] == contract_ref and row[1] == code and row[5] <= on_date <= row[6]:
            return row[4]
    raise ValueError(f"no rate for {contract_ref} {code} on {on_date}")


def _line(
    invoice_id: str,
    line_no: int,
    vendor_id: str,
    contract_ref: str,
    invoice_date: date,
    code: str,
    description: str,
    quantity: Decimal,
    unit: str,
    rate: Decimal,
) -> tuple[Any, ...]:
    amount = (quantity * rate).quantize(Decimal("0.01"))
    return (
        invoice_id,
        line_no,
        vendor_id,
        contract_ref,
        invoice_date,
        code,
        description,
        quantity,
        unit,
        rate,
        amount,
        "USD",
    )


def _invoice_rows(
    schedules: list[tuple[Any, ...]],
) -> tuple[list[tuple[Any, ...]], dict[str, Any]]:
    rows: list[tuple[Any, ...]] = []
    per_invoice: dict[str, Decimal] = {}
    pattern_invoices: dict[str, list[str]] = {"P1": [], "P2": [], "P3": []}

    for invoice_date in _months(date(2024, 7, 1)):
        invoice_id = f"INV-V001-{invoice_date:%Y-%m}"
        lines: list[tuple[str, str, Decimal, str, Decimal]] = []
        for code, description, unit, _ in _SERVICES["MDS-MSA-2024-017"]:
            quantity = {
                "DR-OPS": Decimal(random.randint(24, 30)),
                "DR-STBY": Decimal(random.randint(2, 5)),
                "CRW-OT": Decimal(random.randint(60, 120)),
                "MUD-LOG": Decimal(random.randint(20, 28)),
            }[code]
            rate = _agreed_rate(
                schedules, "MDS-MSA-2024-017", code, invoice_date
            )
            if code == "DR-OPS" and invoice_date in {
                date(2025, 4, 15),
                date(2025, 5, 15),
                date(2025, 6, 15),
            }:
                quantity = {
                    4: Decimal("28"),
                    5: Decimal("29"),
                    6: Decimal("27"),
                }[invoice_date.month]
                rate = Decimal("37800.00")
                pattern_invoices["P1"].append(invoice_id)
                per_invoice[invoice_id] = quantity * Decimal("1800.00")
            if code == "DR-STBY" and invoice_date in {
                date(2025, 11, 15),
                date(2026, 2, 15),
            }:
                quantity = (
                    Decimal("6") if invoice_date.month == 11 else Decimal("4")
                )
                rate = Decimal("37800.00")
                pattern_invoices["P2"].append(invoice_id)
                per_invoice[invoice_id] = quantity * Decimal("7560.00")
            lines.append((code, description, quantity, unit, rate))
        if invoice_date == date(2024, 7, 15):
            lines.append(
                (
                    "DR-MOB",
                    "Mobilization",
                    Decimal("1"),
                    "lump sum",
                    Decimal("450000.00"),
                )
            )
        if invoice_date in {
            date(2026, 1, 15),
            date(2026, 2, 15),
            date(2026, 3, 15),
        }:
            lines.append(
                (
                    "FUEL-SUR",
                    "Fuel surcharge",
                    Decimal("1"),
                    "each",
                    Decimal("12500.00"),
                )
            )
            pattern_invoices["P3"].append(invoice_id)
            per_invoice[invoice_id] = per_invoice.get(
                invoice_id, Decimal("0")
            ) + Decimal("12500.00")
        for line_no, values in enumerate(lines, start=1):
            rows.append(
                _line(
                    invoice_id,
                    line_no,
                    "V001",
                    "MDS-MSA-2024-017",
                    invoice_date,
                    *values,
                )
            )

    control_starts = {
        "V002": ("HSI-SA-2024-031", date(2024, 9, 1)),
        "V003": ("CML-FA-2025-004", date(2025, 1, 1)),
    }
    for vendor_id, (contract_ref, start) in control_starts.items():
        for invoice_date in _months(start):
            invoice_id = f"INV-{vendor_id}-{invoice_date:%Y-%m}"
            for line_no, (code, description, unit, _) in enumerate(
                _SERVICES[contract_ref], start=1
            ):
                quantity = (
                    Decimal("1")
                    if unit in {"lump sum", "call"}
                    else Decimal(random.randint(4, 24))
                )
                rate = _agreed_rate(schedules, contract_ref, code, invoice_date)
                rows.append(
                    _line(
                        invoice_id,
                        line_no,
                        vendor_id,
                        contract_ref,
                        invoice_date,
                        code,
                        description,
                        quantity,
                        unit,
                        rate,
                    )
                )

    pattern_amounts = {
        "P1": sum(
            (
                amount
                for invoice, amount in per_invoice.items()
                if invoice in pattern_invoices["P1"]
            ),
            Decimal("0"),
        ),
        "P2": Decimal("75600.00"),
        "P3": Decimal("37500.00"),
    }
    # February 2026 has both P2 and P3; calculate P2 independently.
    assert pattern_amounts == {
        "P1": Decimal("151200.00"),
        "P2": Decimal("75600.00"),
        "P3": Decimal("37500.00"),
    }
    assert sum(pattern_amounts.values()) == Decimal("264300.00")

    expected = {
        "currency": "USD",
        "overall_total": "264300.00",
        "patterns": {
            "P1": {
                "description": "Year 2 rate applied three months early",
                "variance_status": "ABOVE_CONTRACT_RATE",
                "service_code": "DR-OPS",
                "amount": "151200.00",
                "clause_ref": "7.3 Escalation",
                "invoice_ids": pattern_invoices["P1"],
            },
            "P2": {
                "description": "Standby days billed at operating rate",
                "variance_status": "ABOVE_CONTRACT_RATE",
                "service_code": "DR-STBY",
                "amount": "75600.00",
                "clause_ref": "8.4 Standby",
                "invoice_ids": pattern_invoices["P2"],
            },
            "P3": {
                "description": "Charge not in contract",
                "variance_status": "NOT_IN_RATE_SCHEDULE",
                "service_code": "FUEL-SUR",
                "amount": "37500.00",
                "clause_ref": "8.2 Invoicing",
                "invoice_ids": pattern_invoices["P3"],
            },
        },
        "per_invoice": {
            invoice_id: format(amount, ".2f")
            for invoice_id, amount in sorted(per_invoice.items())
        },
    }
    return rows, expected


def generate() -> dict[str, Any]:
    """Return all deterministic rows and the expected planted answer."""
    random.seed(42)
    schedules = _rates()
    invoices, expected = _invoice_rows(schedules)
    return {
        "vendors": list(VENDORS),
        "vendor_invoices": invoices,
        "contracts": list(CONTRACTS),
        "contract_rate_schedule": schedules,
        "contract_clauses": _clauses(),
        "expected_answers": expected,
    }
