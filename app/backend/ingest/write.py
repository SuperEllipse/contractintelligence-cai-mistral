"""Persist a confirmed extraction to the three contract Iceberg tables."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.backend.ingest.models import ContractExtraction
from app.backend.ingest.vendors import resolve_vendor_id
from common.impala import escape_literal, execute, execute_many_insert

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
    "source_pdf_path",
    "extracted_at",
    "extraction_model",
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


def save(
    extraction: ContractExtraction, storage_uri: str, model: str
) -> dict[str, Any]:
    """Resolve the vendor, replace contract rows, and return the saved extraction."""
    resolved, vendor_warnings = resolve_vendor_id(extraction)
    contract_ref = resolved.header.contract_ref
    ref_literal = escape_literal(contract_ref)
    for table in (
        "contract_clauses",
        "contract_rate_schedule",
        "contracts",
    ):
        execute(
            f"DELETE FROM contracts_demo.{table} "
            f"WHERE contract_ref = {ref_literal}"
        )

    header = resolved.header
    execute_many_insert(
        "contracts_demo.contracts",
        CONTRACT_COLUMNS,
        [
            (
                header.contract_ref,
                header.vendor_id,
                header.vendor_name,
                header.contract_type,
                header.start_date,
                header.end_date,
                header.currency,
                header.ceiling_value,
                header.payment_terms_days,
                storage_uri,
                datetime.now(timezone.utc).replace(tzinfo=None),
                model,
            )
        ],
    )
    execute_many_insert(
        "contracts_demo.contract_rate_schedule",
        RATE_COLUMNS,
        [
            (
                row.contract_ref,
                row.service_code,
                row.description,
                row.unit,
                row.agreed_rate,
                row.valid_from,
                row.valid_to,
                row.clause_ref,
            )
            for row in resolved.rates
        ],
    )
    execute_many_insert(
        "contracts_demo.contract_clauses",
        CLAUSE_COLUMNS,
        [
            (
                clause.contract_ref,
                clause.clause_ref,
                clause.clause_type,
                clause.page,
                clause.clause_text,
            )
            for clause in resolved.clauses
        ],
    )
    return {
        "rows_written": {
            "contracts": 1,
            "contract_rate_schedule": len(resolved.rates),
            "contract_clauses": len(resolved.clauses),
        },
        "extraction": resolved,
        "warnings": vendor_warnings,
    }
