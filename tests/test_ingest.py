import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from app.backend.ingest import extract as extract_module
from app.backend.ingest import ocr as ocr_module
from app.backend.ingest import write as write_module
from app.backend.ingest.models import ContractExtraction, validation_warnings
from app.backend.ingest.storage import storage_key


def meridian_payload(contract_ref: str = "MDS-MSA-2024-017") -> dict:
    periods = [
        ("DR-OPS", "Rig operating day rate", "day", "36000.00", "2024-07-01", "2025-06-30", "7.3 Escalation"),
        ("DR-OPS", "Rig operating day rate", "day", "37800.00", "2025-07-01", "2026-06-30", "7.3 Escalation"),
        ("DR-STBY", "Rig standby rate", "day", "28800.00", "2024-07-01", "2025-06-30", "8.4 Standby"),
        ("DR-STBY", "Rig standby rate", "day", "30240.00", "2025-07-01", "2026-06-30", "8.4 Standby"),
        ("CRW-OT", "Crew overtime", "hour", "185.00", "2024-07-01", "2025-06-30", "7 Rates"),
        ("CRW-OT", "Crew overtime", "hour", "194.25", "2025-07-01", "2026-06-30", "7.3 Escalation"),
        ("MUD-LOG", "Mud logging", "day", "2400.00", "2024-07-01", "2025-06-30", "7 Rates"),
        ("MUD-LOG", "Mud logging", "day", "2520.00", "2025-07-01", "2026-06-30", "7.3 Escalation"),
        ("DR-MOB", "Mobilization", "lump sum", "450000.00", "2024-07-01", "2026-06-30", "7 Rates"),
    ]
    return {
        "header": {
            "contract_ref": contract_ref,
            "vendor_id": "V001",
            "vendor_name": "Meridian Drilling Services",
            "contract_type": "Master Services Agreement",
            "start_date": "2024-07-01",
            "end_date": "2026-06-30",
            "currency": "USD",
            "ceiling_value": "25000000.00",
            "payment_terms_days": 30,
        },
        "rates": [
            {
                "contract_ref": contract_ref,
                "service_code": code,
                "description": description,
                "unit": unit,
                "agreed_rate": rate,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "clause_ref": clause,
            }
            for code, description, unit, rate, valid_from, valid_to, clause in periods
        ],
        "clauses": [
            {
                "contract_ref": contract_ref,
                "clause_ref": "7.3 Escalation",
                "clause_type": "escalation",
                "page": 4,
                "clause_text": "Year 2 rates apply only from the first anniversary.",
            }
        ],
    }


def test_models_and_warnings() -> None:
    payload = meridian_payload()
    payload["rates"][1]["valid_from"] = "2025-06-30"
    extraction = ContractExtraction.model_validate(payload)

    warnings = validation_warnings(extraction)

    assert warnings == [
        "Overlapping rate periods for DR-OPS: "
        "2024-07-01..2025-06-30 and 2025-06-30..2026-06-30"
    ]


def test_extract_canned_meridian_has_exact_nine_rows(
    monkeypatch,
) -> None:
    content = json.dumps(meridian_payload())
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )
    complete = Mock(return_value=response)
    client = SimpleNamespace(chat=SimpleNamespace(complete=complete))
    monkeypatch.setattr(extract_module, "get_client", lambda: client)

    extraction, warnings = extract_module.extract([(1, "contract markdown")])

    assert warnings == []
    assert len(extraction.rates) == 9
    assert [
        (row.service_code, row.agreed_rate, row.valid_from, row.valid_to)
        for row in extraction.rates
    ] == [
        ("DR-OPS", Decimal("36000.00"), date(2024, 7, 1), date(2025, 6, 30)),
        ("DR-OPS", Decimal("37800.00"), date(2025, 7, 1), date(2026, 6, 30)),
        ("DR-STBY", Decimal("28800.00"), date(2024, 7, 1), date(2025, 6, 30)),
        ("DR-STBY", Decimal("30240.00"), date(2025, 7, 1), date(2026, 6, 30)),
        ("CRW-OT", Decimal("185.00"), date(2024, 7, 1), date(2025, 6, 30)),
        ("CRW-OT", Decimal("194.25"), date(2025, 7, 1), date(2026, 6, 30)),
        ("MUD-LOG", Decimal("2400.00"), date(2024, 7, 1), date(2025, 6, 30)),
        ("MUD-LOG", Decimal("2520.00"), date(2025, 7, 1), date(2026, 6, 30)),
        ("DR-MOB", Decimal("450000.00"), date(2024, 7, 1), date(2026, 6, 30)),
    ]
    assert complete.call_args.kwargs["temperature"] == 0
    assert complete.call_args.kwargs["response_format"]["type"] == "json_schema"


def test_ocr_inlines_attached_table(monkeypatch) -> None:
    page = SimpleNamespace(
        index=0,
        markdown="Before\n\n[tbl-0.md](tbl-0.md)\n\nAfter",
        tables=[
            SimpleNamespace(
                id="tbl-0.md",
                content="| Code | Rate |\n| --- | --- |\n| DR-OPS | 36000 |",
            )
        ],
    )
    process = Mock(return_value=SimpleNamespace(pages=[page]))
    client = SimpleNamespace(ocr=SimpleNamespace(process=process))
    monkeypatch.setattr(ocr_module, "get_client", lambda: client)

    pages = ocr_module.ocr_pdf(b"%PDF")

    assert pages == [
        (
            1,
            "Before\n\n| Code | Rate |\n| --- | --- |\n| DR-OPS | 36000 |\n\nAfter",
        )
    ]


def test_write_escapes_contract_ref_and_writes_all_tables(monkeypatch) -> None:
    extraction = ContractExtraction.model_validate(meridian_payload("MDS'O"))
    execute = Mock()
    insert = Mock()
    monkeypatch.setattr(write_module, "execute", execute)
    monkeypatch.setattr(write_module, "execute_many_insert", insert)

    counts = write_module.save(extraction, "s3a://bucket/MDS-O.pdf", "model")

    assert counts == {
        "contracts": 1,
        "contract_rate_schedule": 9,
        "contract_clauses": 1,
    }
    assert execute.call_count == 3
    assert all("WHERE contract_ref = 'MDS''O'" in call.args[0] for call in execute.call_args_list)
    assert [call.args[0] for call in insert.call_args_list] == [
        "contracts_demo.contracts",
        "contracts_demo.contract_rate_schedule",
        "contracts_demo.contract_clauses",
    ]
    assert insert.call_args_list[0].args[2][0][9] == "s3a://bucket/MDS-O.pdf"


def test_storage_key_naming() -> None:
    assert storage_key(" MDS-MSA-2024-017 ") == "MDS-MSA-2024-017.pdf"
    assert storage_key("../unsafe contract.pdf") == "unsafe-contract.pdf"
