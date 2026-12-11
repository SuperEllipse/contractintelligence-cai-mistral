import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from app.backend.ingest import extract as extract_module
from app.backend.ingest import jobs as jobs_module
from app.backend.ingest import ocr as ocr_module
from app.backend.ingest import vendors as vendors_module
from app.backend.ingest import write as write_module
from app.backend.ingest.models import ContractExtraction, validation_warnings
from app.backend.ingest.confidence import OCRDocument, OCRPage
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
    payload = {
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
    for item in [payload["header"], *payload["rates"], *payload["clauses"]]:
        item["evidence"] = [
            {"field": field, "derived": False, "sources": []}
            for field in item
        ]
    return payload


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
    monkeypatch.setenv("MISTRAL_EXTRACT_MODE", "single")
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


def test_split_extract_merges_parallel_results(monkeypatch) -> None:
    monkeypatch.setenv("MISTRAL_EXTRACT_MODE", "split")
    payload = meridian_payload()

    def complete(**kwargs):
        schema_name = kwargs["response_format"]["json_schema"]["name"]
        if schema_name == "contract_header_rates":
            content = json.dumps(
                {"header": payload["header"], "rates": payload["rates"]}
            )
        else:
            content = json.dumps({"clauses": payload["clauses"]})
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    complete_mock = Mock(side_effect=complete)
    client = SimpleNamespace(chat=SimpleNamespace(complete=complete_mock))
    monkeypatch.setattr(extract_module, "get_client", lambda: client)

    extraction, warnings = extract_module.extract([(1, "contract markdown")])

    assert len(extraction.rates) == 9
    assert len(extraction.clauses) == 1
    assert warnings == []
    assert complete_mock.call_count == 2


def test_ocr_preserves_inline_table_and_page_offsets(monkeypatch) -> None:
    page = SimpleNamespace(
        index=0,
        markdown="Before\n\n| Code | Rate |\n| --- | --- |\n| DR-OPS | 36000 |\n\nAfter",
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
    monkeypatch.setattr(
        write_module, "resolve_vendor_id", lambda value: (value, [])
    )
    monkeypatch.setattr(write_module, "execute", execute)
    monkeypatch.setattr(write_module, "execute_many_insert", insert)

    result = write_module.save(extraction, "s3a://bucket/MDS-O.pdf", "model")

    assert result["rows_written"] == {
        "contracts": 1,
        "contract_rate_schedule": 9,
        "contract_clauses": 1,
    }
    assert result["extraction"].header.vendor_id == "V001"
    assert result["warnings"] == []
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


def test_vendor_resolution_prefers_case_insensitive_exact(monkeypatch) -> None:
    monkeypatch.setattr(
        vendors_module,
        "query",
        Mock(
            return_value=[
                {"vendor_id": "V001", "vendor_name": "MERIDIAN DRILLING SERVICES"},
                {"vendor_id": "V999", "vendor_name": "Meridian Drilling Services East"},
            ]
        ),
    )
    extraction = ContractExtraction.model_validate(meridian_payload())
    extraction.header.vendor_id = "MDS"

    resolved, warnings = vendors_module.resolve_vendor_id(extraction)

    assert resolved.header.vendor_id == "V001"
    assert warnings == []
    assert extraction.header.vendor_id == "MDS"


def test_vendor_resolution_uses_single_contains_match(monkeypatch) -> None:
    monkeypatch.setattr(
        vendors_module,
        "query",
        Mock(
            return_value=[
                {"vendor_id": "V001", "vendor_name": "Meridian Drilling Services"},
                {"vendor_id": "V002", "vendor_name": "Halden Subsea Inspection"},
            ]
        ),
    )
    payload = meridian_payload()
    payload["header"]["vendor_name"] = "Meridian Drilling"
    extraction = ContractExtraction.model_validate(payload)

    resolved, warnings = vendors_module.resolve_vendor_id(extraction)

    assert resolved.header.vendor_id == "V001"
    assert warnings == []


def test_vendor_resolution_keeps_extracted_id_when_no_match(monkeypatch) -> None:
    monkeypatch.setattr(
        vendors_module,
        "query",
        Mock(return_value=[{"vendor_id": "V002", "vendor_name": "Halden"}]),
    )
    extraction = ContractExtraction.model_validate(meridian_payload())
    extraction.header.vendor_id = "MDS"

    resolved, warnings = vendors_module.resolve_vendor_id(extraction)

    assert resolved.header.vendor_id == "MDS"
    assert "no match" in warnings[0]


def test_vendor_resolution_keeps_extracted_id_when_ambiguous(monkeypatch) -> None:
    monkeypatch.setattr(
        vendors_module,
        "query",
        Mock(
            return_value=[
                {"vendor_id": "V001", "vendor_name": "Meridian Drilling North"},
                {"vendor_id": "V009", "vendor_name": "Meridian Drilling South"},
            ]
        ),
    )
    payload = meridian_payload()
    payload["header"]["vendor_name"] = "Meridian Drilling"
    extraction = ContractExtraction.model_validate(payload)
    extraction.header.vendor_id = "MDS"

    resolved, warnings = vendors_module.resolve_vendor_id(extraction)

    assert resolved.header.vendor_id == "MDS"
    assert "2 contains matches" in warnings[0]


def test_job_runner_persists_ready_result(tmp_path, monkeypatch) -> None:
    extraction = ContractExtraction.model_validate(meridian_payload())
    extraction.header.vendor_id = "MDS"
    resolved = extraction.model_copy(deep=True)
    resolved.header.vendor_id = "V001"
    monkeypatch.setattr(
        jobs_module, "store_pdf", lambda data, key: f"s3a://raw/{key}.pdf"
    )
    monkeypatch.setattr(
        jobs_module, "ocr_document", lambda data: OCRDocument([OCRPage(1, "markdown")])
    )
    monkeypatch.setattr(
        jobs_module, "extract", lambda pages: (extraction, [])
    )
    monkeypatch.setattr(
        jobs_module, "resolve_vendor_id", lambda value: (resolved, [])
    )
    runner = jobs_module.IngestJobRunner(
        uploads_dir=tmp_path, max_workers=1
    )
    try:
        job_id = runner.submit(b"%PDF")
        job = runner.wait(job_id, timeout=5)
    finally:
        runner.shutdown()

    assert job["stage"] == "ready"
    assert job["result"]["extraction"]["header"]["vendor_id"] == "V001"
    assert job["result"]["pages"] == 1
    assert job["result"]["confidence"]["header"]["contract_ref"]["level"] == "unknown"
    assert "ocr" not in job["result"]
    assert "ocr_model" in job["result"]
    assert set(job["timings"]) == {"storing", "ocr", "extracting"}
    assert all("seconds" in timing for timing in job["timings"].values())
    persisted = json.loads((tmp_path / f"{job_id}.json").read_text())
    assert persisted == job


def test_job_runner_records_failed_stage(tmp_path, monkeypatch) -> None:
    def fail_store(data, key):
        raise RuntimeError("storage unavailable")

    monkeypatch.setattr(jobs_module, "store_pdf", fail_store)
    runner = jobs_module.IngestJobRunner(
        uploads_dir=tmp_path, max_workers=1
    )
    try:
        job_id = runner.submit(b"%PDF")
        job = runner.wait(job_id, timeout=5)
    finally:
        runner.shutdown()

    assert job["stage"] == "failed"
    assert job["error"] == "storage unavailable"
    assert "finished_at" in job["timings"]["storing"]
