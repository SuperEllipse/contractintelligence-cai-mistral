"""Validated models for contract terms extracted from PDFs."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExtractionModel(BaseModel):
    """Strict base model so unexpected model output is rejected."""

    model_config = ConfigDict(extra="forbid")


class SourceReference(ExtractionModel):
    page: int = Field(ge=1, description="One-based OCR page number.")
    block_id: str = Field(min_length=1, description="Exact SOURCE block identifier.")
    quote: str = Field(min_length=1, description="Verbatim supporting text from that block.")


class FieldEvidence(ExtractionModel):
    field: str = Field(min_length=1, description="Field name on this header, rate, or clause.")
    derived: bool = Field(description="True if the value was calculated or inferred, not transcribed.")
    sources: list[SourceReference] = Field(description="Supporting OCR blocks; empty if unknown.")


class EvidencedModel(ExtractionModel):
    evidence: list[FieldEvidence] = Field(
        description="Source evidence for each field. Never generate confidence scores.",
    )

    @model_validator(mode="after")
    def require_evidence_entry_for_each_field(self):
        fields = set(type(self).model_fields) - {"evidence"}
        supplied = [item.field for item in self.evidence]
        if len(supplied) != len(set(supplied)) or set(supplied) != fields:
            missing = sorted(fields - set(supplied))
            unexpected = sorted(set(supplied) - fields)
            raise ValueError(
                "evidence must contain exactly one entry per data field "
                f"(missing={missing}, unexpected={unexpected})"
            )
        return self


class ContractHeader(EvidencedModel):
    contract_ref: str = Field(min_length=1)
    vendor_id: str = Field(min_length=1)
    vendor_name: str = Field(min_length=1)
    contract_type: str = Field(min_length=1)
    start_date: date
    end_date: date
    currency: str = Field(min_length=3, max_length=3)
    ceiling_value: Decimal
    payment_terms_days: int = Field(ge=0)


class RateRow(EvidencedModel):
    contract_ref: str = Field(min_length=1)
    service_code: str = Field(min_length=1)
    description: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    agreed_rate: Decimal = Field(ge=0)
    valid_from: date
    valid_to: date
    clause_ref: str = Field(min_length=1)


class Clause(EvidencedModel):
    contract_ref: str = Field(min_length=1)
    clause_ref: str = Field(min_length=1)
    clause_type: str = Field(min_length=1)
    page: int = Field(ge=1)
    clause_text: str = Field(min_length=1)


class ContractExtraction(ExtractionModel):
    header: ContractHeader
    rates: list[RateRow]
    clauses: list[Clause]


class HeaderRatesExtraction(ExtractionModel):
    header: ContractHeader
    rates: list[RateRow]


class ClausesExtraction(ExtractionModel):
    clauses: list[Clause]


def validation_warnings(extraction: ContractExtraction) -> list[str]:
    """Return non-fatal semantic issues in an otherwise valid extraction."""
    warnings: list[str] = []
    header = extraction.header
    if not header.contract_ref.strip():
        warnings.append("Missing contract_ref")
    if header.start_date > header.end_date:
        warnings.append("Contract start_date is after end_date")
    if not extraction.rates:
        warnings.append("No rate rows extracted")

    periods: dict[str, list[RateRow]] = {}
    for index, rate in enumerate(extraction.rates, start=1):
        if rate.valid_from > rate.valid_to:
            warnings.append(
                f"Rate row {index} ({rate.service_code}) has valid_from after valid_to"
            )
        if rate.contract_ref != header.contract_ref:
            warnings.append(
                f"Rate row {index} contract_ref differs from header contract_ref"
            )
        periods.setdefault(rate.service_code, []).append(rate)

    for service_code, rows in periods.items():
        ordered = sorted(rows, key=lambda row: (row.valid_from, row.valid_to))
        for previous, current in zip(ordered, ordered[1:]):
            if current.valid_from <= previous.valid_to:
                warnings.append(
                    f"Overlapping rate periods for {service_code}: "
                    f"{previous.valid_from}..{previous.valid_to} and "
                    f"{current.valid_from}..{current.valid_to}"
                )

    for index, clause in enumerate(extraction.clauses, start=1):
        if clause.contract_ref != header.contract_ref:
            warnings.append(
                f"Clause {index} contract_ref differs from header contract_ref"
            )
    return warnings
