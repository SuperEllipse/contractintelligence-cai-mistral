"""Offline coverage for value-aligned word confidence, without live API calls."""

import re
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.backend.ingest import extract as extract_module
from app.backend.ingest import ocr as ocr_module
from app.backend.ingest import vendors as vendors_module
from app.backend.ingest.confidence import (
    OCRBlock, OCRDocument, OCRPage, OCRWord, build_confidence, document_prompt,
)
from app.backend.ingest.models import ContractExtraction, FieldEvidence
from common.config import ConfigurationError, get_settings
from tests.test_ingest import meridian_payload


@pytest.fixture(autouse=True)
def confidence_thresholds(monkeypatch):
    monkeypatch.setenv("OCR_CONFIDENCE_ORANGE_THRESHOLD", "0.80")
    monkeypatch.setenv("OCR_CONFIDENCE_GREEN_THRESHOLD", "0.95")


def document(text="Contract reference: MDS-MSA-2024-017", score=0.98):
    words = [OCRWord(match[0], match.start(), score) for match in re.finditer(r"\S+", text)]
    return OCRDocument([
        OCRPage(1, text, [OCRBlock(1, "p1-b1", text, start_index=0)], words),
    ], "mistral-ocr-4-1")


def extraction_with_evidence(field="contract_ref", quote="MDS-MSA-2024-017", derived=False):
    extraction = ContractExtraction.model_validate(meridian_payload())
    extraction.header.evidence = [
        item for item in extraction.header.evidence if item.field != field
    ] + [FieldEvidence.model_validate({
        "field": field, "derived": derived,
        "sources": [{"page": 1, "block_id": "p1-b1", "quote": quote}],
    })]
    return extraction


@pytest.mark.parametrize("score,level", [
    (1.0, "high"), (0.95, "high"), (0.94, "medium"),
    (0.80, "medium"), (0.79, "low"), (0.0, "low"), (None, "unknown"),
])
def test_confidence_boundaries(score, level):
    result = build_confidence(extraction_with_evidence(), document(score=score))
    field = result["header"]["contract_ref"]
    assert field["score"] == score
    assert field["level"] == level
    assert field["sources"][0]["words"][0]["text"] == "MDS-MSA-2024-017"
    assert result["metric"] == "minimum_matched_word_confidence"


def test_unrelated_low_confidence_word_does_not_colour_the_value():
    source = document()
    source.pages[0].words[0] = OCRWord("Contract", 0, 0.1)
    result = build_confidence(extraction_with_evidence(quote=source.pages[0].markdown), source)
    assert result["header"]["contract_ref"]["score"] == 0.98


@pytest.mark.parametrize("text,field,quote", [
    ("**Contract Number:** MDS-MSA-2024-017", "contract_ref", "Contract Number: MDS-MSA-2024-017"),
    ("**Ceiling Value:** $25,000,000.00", "ceiling_value", "Ceiling Value: $25,000,000.00"),
    ("**Term:** 01 July 2024 to 30 June 2026", "start_date", "Term: 01 July 2024 to 30 June 2026"),
    ("**Term:** 01 July 2024 to 30 June 2026", "end_date", "Term: 01 July 2024 to 30 June 2026"),
    ("Invoices are payable 30 days after receipt.", "payment_terms_days", "Invoices are payable 30 days after receipt."),
    ("Payment terms: 30.", "payment_terms_days", "Payment terms: 30."),
])
def test_formatted_values_align_to_original_word_offsets(text, field, quote):
    result = build_confidence(extraction_with_evidence(field, quote), document(text))
    assert result["header"][field]["score"] == 0.98


@pytest.mark.parametrize("text,quote", [
    ("Contract reference: OTHER-REF", "OTHER-REF"),
    ("MDS-MSA-2024-017 MDS-MSA-2024-017", "MDS-MSA-2024-017"),
    ("Contract reference: MDS-MSA-2024-017", "invented quote"),
    ("Contract reference: MDS-MSA-2024-017", "   "),
])
def test_missing_mismatched_or_ambiguous_values_stay_grey(text, quote):
    field = build_confidence(extraction_with_evidence(quote=quote), document(text))["header"]["contract_ref"]
    assert field["score"] is None
    assert field["sources"] == []


def test_missing_word_coverage_stays_grey():
    source = document()
    source.pages[0].words.pop()
    assert build_confidence(extraction_with_evidence(), source)["header"]["contract_ref"]["score"] is None


def test_derived_value_uses_input_words_and_is_labeled():
    source = document("Escalation applies after the first anniversary.")
    source.pages[0].words[0] = OCRWord("Escalation", 0, 0.60)
    extraction = extraction_with_evidence("end_date", source.pages[0].markdown, derived=True)
    field = build_confidence(extraction, source)["header"]["end_date"]
    assert field["score"] == 0.60
    assert field["derived"] is True
    assert "calculation not verified" in field["reason"]


def test_multiword_value_uses_its_lowest_word_score():
    text = "Vendor: Meridian Drilling Services"
    source = document(text)
    source.pages[0].words[2] = OCRWord("Drilling", text.index("Drilling"), 0.60)
    field = build_confidence(
        extraction_with_evidence("vendor_name", text), source,
    )["header"]["vendor_name"]
    assert field["score"] == 0.60
    assert field["level"] == "low"


def test_partial_word_coverage_stays_grey():
    source = document("Meridian Drilling Services")
    source.pages[0].words.pop()
    field = build_confidence(
        extraction_with_evidence("vendor_name", "Meridian Drilling Services"), source,
    )["header"]["vendor_name"]
    assert field["score"] is None


def test_literal_underscores_are_not_treated_as_formatting():
    extraction = extraction_with_evidence(quote="ABC__DEF__GHI")
    extraction.header.contract_ref = "ABCDEFGHI"
    assert build_confidence(extraction, document("ABC__DEF__GHI"))["header"]["contract_ref"]["score"] is None


def test_clause_text_cannot_be_scored_from_a_partial_quote():
    text = "Only this sentence is supported."
    extraction = ContractExtraction.model_validate(meridian_payload())
    extraction.clauses[0].clause_text = text + " An invented extra sentence."
    extraction.clauses[0].evidence = [
        item for item in extraction.clauses[0].evidence if item.field != "clause_text"
    ] + [FieldEvidence.model_validate({
        "field": "clause_text", "derived": True,
        "sources": [{"page": 1, "block_id": "p1-b1", "quote": text}],
    })]
    assert build_confidence(extraction, document(text))["clauses"][0]["clause_text"]["score"] is None


def test_table_cell_scores_only_its_value_words():
    text = "| DR-OPS | day | $36,000.00 |\n| DR-STBY | day | $28,800.00 |"
    extraction = ContractExtraction.model_validate(meridian_payload())
    extraction.rates[0].evidence = [
        item for item in extraction.rates[0].evidence if item.field != "agreed_rate"
    ] + [FieldEvidence.model_validate({
        "field": "agreed_rate", "derived": False,
        "sources": [{"page": 1, "block_id": "p1-b1", "quote": "| DR-OPS | day | $36,000.00 |"}],
    })]
    result = build_confidence(extraction, document(text))
    assert result["rates"][0]["agreed_rate"]["score"] == 0.98
    assert [word["text"] for word in result["rates"][0]["agreed_rate"]["sources"][0]["words"]] == ["$36,000.00"]


def test_document_prompt_preserves_text_without_duplication():
    source = document()
    source.pages[0].blocks.append(OCRBlock(1, "p1-b2", "unaligned block"))
    prompt = document_prompt(source)
    assert "[SOURCE page=1 block=p1-b1]" in prompt
    assert prompt.count("MDS-MSA-2024-017") == 1
    assert "p1-b2" not in prompt


def test_ocr_preserves_offsets_and_rejects_invalid_word_entries(monkeypatch):
    text = "Contract reference: MDS-MSA-2024-017"
    process = Mock(return_value={
        "model": "mistral-ocr-4-1", "pages": [{
            "index": 0, "markdown": text,
            "blocks": [{"content": text, "top_left_x": 10}],
            "confidence_scores": {"word_confidence_scores": [
                {"text": "MDS-MSA-2024-017", "start_index": text.index("MDS"), "confidence": 0.98},
                {"text": "wrong text", "start_index": 0, "confidence": 0.99},
                {"text": "Contract", "start_index": -1, "confidence": 0.99},
                {"text": "Contract", "start_index": True, "confidence": 0.99},
            ]},
        }],
    })
    monkeypatch.setattr(ocr_module, "get_client", lambda: SimpleNamespace(ocr=SimpleNamespace(process=process)))
    result = ocr_module.ocr_document(b"%PDF")
    assert result.pages[0].markdown == text
    assert len(result.pages[0].words) == 1
    assert result.pages[0].words[0].confidence == 0.98
    assert result.pages[0].blocks[0].start_index == 0
    assert process.call_args.kwargs["confidence_scores_granularity"] == "word"
    assert process.call_args.kwargs["table_format"] is None


@pytest.mark.parametrize("value", [None, True, "bad", -0.1, 98, float("nan"), float("inf")])
def test_ocr_does_not_invent_or_rescale_scores(value):
    assert ocr_module._score(value) is None


@pytest.mark.parametrize("mode", ["single", "split"])
def test_extraction_receives_marked_sources_in_both_modes(monkeypatch, mode):
    monkeypatch.setenv("MISTRAL_EXTRACT_MODE", mode)
    calls = []
    payload = meridian_payload()

    def complete(model_type, schema_name, system_prompt, user_prompt, model):
        calls.append((system_prompt, user_prompt))
        if schema_name == "contract_header_rates":
            return model_type.model_validate({"header": payload["header"], "rates": payload["rates"]})
        if schema_name == "contract_clauses":
            return model_type.model_validate({"clauses": payload["clauses"]})
        return model_type.model_validate(payload)

    monkeypatch.setattr(extract_module, "_complete_validated", complete)
    extraction, _ = extract_module.extract(document())
    assert len(extraction.rates) == 9
    assert len(calls) == (1 if mode == "single" else 2)
    assert all("[SOURCE page=1 block=p1-b1]" in prompt for _, prompt in calls)


def test_governed_vendor_id_does_not_inherit_ocr_confidence(monkeypatch):
    extraction = extraction_with_evidence()
    monkeypatch.setattr(vendors_module, "query", lambda *args, **kwargs: [
        {"vendor_id": "V001", "vendor_name": extraction.header.vendor_name},
    ])
    resolved, _ = vendors_module.resolve_vendor_id(extraction)
    evidence = next(item for item in resolved.header.evidence if item.field == "vendor_id")
    assert evidence.derived is True
    assert evidence.sources == []


@pytest.mark.parametrize("value", ["bad", "nan", "inf", "-0.1", "1.1"])
def test_invalid_thresholds_fail_clearly(monkeypatch, value):
    monkeypatch.setenv("OCR_CONFIDENCE_GREEN_THRESHOLD", value)
    with pytest.raises(ConfigurationError, match="between 0 and 1"):
        get_settings()


def test_thresholds_must_be_ordered(monkeypatch):
    monkeypatch.setenv("OCR_CONFIDENCE_ORANGE_THRESHOLD", "0.95")
    with pytest.raises(ConfigurationError, match="below green"):
        get_settings()


def test_model_generated_confidence_is_rejected():
    with pytest.raises(ValidationError):
        FieldEvidence.model_validate({
            "field": "contract_ref", "derived": False, "sources": [], "confidence": 0.99,
        })


@pytest.mark.parametrize("missing", [True, False])
def test_evidence_array_and_field_coverage_are_required(missing):
    payload = meridian_payload()
    if missing:
        del payload["header"]["evidence"]
    else:
        payload["header"]["evidence"] = []
    with pytest.raises(ValidationError, match="evidence"):
        ContractExtraction.model_validate(payload)
