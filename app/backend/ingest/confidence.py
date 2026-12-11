"""Link extraction evidence to OCR scores; never trust model-generated scores."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
import re
from typing import Any

from app.backend.ingest.models import ContractExtraction, EvidencedModel
from common.config import get_settings


@dataclass(frozen=True)
class OCRBlock:
    page: int
    block_id: str
    content: str
    start_index: int | None = None
    bounds: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class OCRWord:
    text: str
    start_index: int
    confidence: float | None


@dataclass(frozen=True)
class OCRPage:
    page: int
    markdown: str
    blocks: list[OCRBlock] = field(default_factory=list)
    words: list[OCRWord] = field(default_factory=list)


@dataclass(frozen=True)
class OCRDocument:
    pages: list[OCRPage]
    model: str | None = None


def _normalised_text(text: str) -> tuple[str, list[int]]:
    """Ignore paired Markdown formatting while retaining original character offsets."""
    formatting: set[int] = set()
    for match in re.finditer(r"(?<!\\)(\*\*|__|~~|`+)(?=\S)(.+?)(?<=\S)\1", text, re.DOTALL):
        if match[1] == "__" and (
            (match.start() > 0 and (text[match.start() - 1].isalnum() or text[match.start() - 1] == "_"))
            or (match.end() < len(text) and (text[match.end()].isalnum() or text[match.end()] == "_"))
        ):
            continue
        size = len(match[1])
        formatting.update(range(match.start(), match.start() + size))
        formatting.update(range(match.end() - size, match.end()))
    characters: list[str] = []
    offsets: list[int] = []
    for index, char in enumerate(text):
        if index in formatting:
            continue
        if char.isspace():
            if not characters or characters[-1] == " ":
                continue
            char = " "
        characters.append(char)
        offsets.append(index)
    if characters and characters[-1] == " ":
        characters.pop()
        offsets.pop()
    return "".join(characters), offsets


def _unique_span(text: str, value: str) -> tuple[int, int] | None:
    if not value:
        return None
    pattern = (r"(?<!\w)" if value[0].isalnum() else "") + re.escape(value)
    pattern += r"(?!\w)" if value[-1].isalnum() else ""
    matches = list(re.finditer(pattern, text))
    return matches[0].span() if len(matches) == 1 else None


def _value_span(text: str, value: Any) -> tuple[int, int] | None:
    if isinstance(value, (Decimal, int)):
        matches = [
            match.span() for match in re.finditer(
                r"(?<![\w.,+-])\d+(?:,\d{3})*(?:\.\d+)?(?!\w|[.,]\d)", text
            ) if Decimal(match[0].replace(",", "")) == value
        ]
    elif isinstance(value, date):
        # shortcut: explicit common date formats only; add formats when real documents need them.
        candidates = {value.isoformat()}
        for pattern in ("%d %B %Y", "%d %b %Y", "%B %d, %Y"):
            candidates.add(value.strftime(pattern))
        candidates.update(candidate.lstrip("0") for candidate in list(candidates))
        matches = [span for candidate in candidates if (span := _unique_span(text, candidate))]
    else:
        span = _unique_span(text, _normalised_text(str(value))[0])
        matches = [span] if span else []
    spans = set(matches)
    return spans.pop() if len(spans) == 1 else None


def _source_words(
    page: OCRPage, block: OCRBlock, quote: str, value: Any, derived: bool,
) -> list[OCRWord]:
    if block.start_index is None:
        return []
    text, offsets = _normalised_text(block.content)
    span = _unique_span(text, _normalised_text(quote)[0])
    if span is None:
        return []
    start, end = span
    if not derived:
        value_span = _value_span(text[start:end], value)
        if value_span is None:
            return []
        start, end = start + value_span[0], start + value_span[1]
    absolute_start = block.start_index + offsets[start]
    absolute_end = block.start_index + offsets[end - 1] + 1
    words = [
        word for word in page.words
        if word.start_index < absolute_end and word.start_index + len(word.text) > absolute_start
    ]
    covered = {
        index for word in words
        for index in range(word.start_index, word.start_index + len(word.text))
    }
    required = {
        block.start_index + offsets[index]
        for index in range(start, end) if not text[index].isspace() and text[index] != "|"
    }
    return words if required and required <= covered else []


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
    pages: dict[int, OCRPage],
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
            if name == "clause_text":
                copied = _normalised_text(" ".join(source.quote for source in item.sources))[0]
                verified = copied == _normalised_text(model.clause_text)[0]
            for source in item.sources:
                block = blocks.get((source.page, source.block_id))
                if not verified or block is None:
                    verified = False
                    break
                words = _source_words(
                    pages[source.page], block, source.quote, getattr(model, name),
                    item.derived or name == "clause_text",
                )
                if not words:
                    verified = False
                    break
                score = min(word.confidence for word in words) if all(
                    word.confidence is not None for word in words
                ) else None
                record["sources"].append({
                    "page": block.page,
                    "block_id": block.block_id,
                    "quote": source.quote,
                    "confidence": score,
                    "words": [
                        {"text": word.text, "start_index": word.start_index, "confidence": word.confidence}
                        for word in words
                    ],
                    "bounds": block.bounds,
                })
            if not verified:
                record["sources"] = []
                record["reason"] = "Source quote/value is missing, ambiguous, or not covered by OCR word offsets"
            elif all(source["confidence"] is not None for source in record["sources"]):
                score = min(source["confidence"] for source in record["sources"])
                record.update(
                    score=score,
                    level="high" if score >= green else "medium" if score >= orange else "low",
                    reason="Lowest OCR word confidence across matched value words" if not item.derived
                    else "Lowest OCR word confidence across cited input words; calculation not verified",
                )
            else:
                record["reason"] = "OCR confidence unavailable for one or more matched words"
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
    pages = {page.page: page for page in document.pages}
    return {
        "metric": "minimum_matched_word_confidence",
        "thresholds": {"orange": orange, "green": green},
        "header": _field_confidence(extraction.header, blocks, pages, orange, green),
        "rates": [_field_confidence(row, blocks, pages, orange, green) for row in extraction.rates],
        "clauses": [_field_confidence(row, blocks, pages, orange, green) for row in extraction.clauses],
    }
