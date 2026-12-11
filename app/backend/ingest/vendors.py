"""Resolve model-extracted vendor ids against governed vendor data."""

from __future__ import annotations

from app.backend.ingest.models import ContractExtraction, FieldEvidence
from common.impala import query


def resolve_vendor_id(
    extraction: ContractExtraction,
) -> tuple[ContractExtraction, list[str]]:
    """Return a copy with a uniquely matched vendor id, or a warning."""
    rows = query(
        "SELECT vendor_id, vendor_name FROM contracts_demo.vendors",
        role="writer",
    )
    wanted = extraction.header.vendor_name.strip().casefold()
    exact = [
        row for row in rows if str(row["vendor_name"]).strip().casefold() == wanted
    ]
    candidates = exact
    match_type = "exact"
    if not candidates:
        candidates = [
            row
            for row in rows
            if wanted in str(row["vendor_name"]).strip().casefold()
            or str(row["vendor_name"]).strip().casefold() in wanted
        ]
        match_type = "contains"

    resolved = extraction.model_copy(deep=True)
    if len(candidates) == 1:
        resolved.header.vendor_id = str(candidates[0]["vendor_id"])
        # Governed vendor identity is resolved from Iceberg, not OCR.
        resolved.header.evidence = [
            item for item in resolved.header.evidence if item.field != "vendor_id"
        ] + [FieldEvidence(field="vendor_id", derived=True, sources=[])]
        return resolved, []

    reason = "no match" if not candidates else f"{len(candidates)} {match_type} matches"
    return resolved, [
        f"Vendor id not resolved for {extraction.header.vendor_name!r}: "
        f"{reason}; kept extracted value {extraction.header.vendor_id!r}"
    ]
