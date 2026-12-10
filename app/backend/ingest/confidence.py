"""Link extraction evidence to OCR scores; never trust model-generated scores."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.backend.ingest.models import ContractExtraction, EvidencedModel
from common.config import get_settings


@dataclass(frozen=True)
class OCRBlock:
    page: int
    block_id: str
    content: str
    confidence: float | None = None
    minimum_confidence: float | None = None
    bounds: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class OCRPage:
    page: int
    markdown: str
    blocks: list[OCRBlock] = field(default_factory=list)


@dataclass(frozen=True)
class OCRDocument:
    pages: list[OCRPage]
    model: str | None = None


def _normalise(text: str) -> str:
    return " ".join(text.split())


def document_prompt(document: OCRDocument) -> str:
    """Label matching source blocks without replacing or duplicating OCR text."""
    pages: list[str] = []
    for page in document.pages:
        text = page.markdown
        cursor = 0
        pieces: list[str] = []
        for block in page.blocks:
            if not block.content.strip():
                continue
            start = text.find(block.content, cursor)
            if start < 0:
                # Preserve the full page; unaligned blocks do not get fabricated links.
                continue
            end = start + len(block.content)
            pieces.extend([
                text[cursor:start],
                f"\n[SOURCE page={page.page} block={block.block_id}]\n",
                text[start:end],
                "\n[/SOURCE]\n",
            ])
            cursor = end
        pieces.append(text[cursor:])
        pages.append(f"--- OCR PAGE {page.page} ---\n" + "".join(pieces))
    return "\n\n".join(pages)


def _field_confidence(
    model: EvidencedModel,
    blocks: dict[tuple[int, str], OCRBlock],
    orange: float,
    green: float,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in type(model).model_fields:
        if name == "evidence":
            continue
        matches = [item for item in model.evidence if item.field == name]
        item = matches[0] if len(matches) == 1 else None
        record: dict[str, Any] = {
            "score": None,
            "level": "unknown",
            "derived": item.derived if item else False,
            "sources": [],
            "reason": "No verified OCR source evidence",
        }
        if item and item.sources:
            verified = True
            for source in item.sources:
                block = blocks.get((source.page, source.block_id))
                quote = _normalise(source.quote)
                if block is None or not quote or quote not in _normalise(block.content):
                    verified = False
                    break
                record["sources"].append({
                    "page": block.page,
                    "block_id": block.block_id,
                    "quote": source.quote,
                    "confidence": block.confidence,
                    "minimum_confidence": block.minimum_confidence,
                    "bounds": block.bounds,
                })
            if not verified:
                record["sources"] = []
                record["reason"] = "Source reference or supporting quote could not be verified"
            elif all(source["confidence"] is not None for source in record["sources"]):
                score = min(source["confidence"] for source in record["sources"])
                record.update(
                    score=score,
                    level="high" if score >= green else "medium" if score >= orange else "low",
                    reason="Lowest average OCR content confidence across cited source blocks",
                )
            else:
                record["reason"] = "OCR confidence unavailable for one or more source blocks"
        result[name] = record
    return result


def build_confidence(extraction: ContractExtraction, document: OCRDocument) -> dict[str, Any]:
    settings = get_settings()
    orange = settings.ocr_confidence_orange_threshold
    green = settings.ocr_confidence_green_threshold
    blocks = {
        (block.page, block.block_id): block
        for page in document.pages for block in page.blocks
    }
    return {
        "metric": "source_block_average_content_confidence",
        "thresholds": {"orange": orange, "green": green},
        "header": _field_confidence(extraction.header, blocks, orange, green),
        "rates": [_field_confidence(row, blocks, orange, green) for row in extraction.rates],
        "clauses": [_field_confidence(row, blocks, orange, green) for row in extraction.clauses],
    }
