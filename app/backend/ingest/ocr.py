"""Read PDF pages with Mistral OCR."""

from __future__ import annotations

import base64
import math
from typing import Any

from app.backend.ingest.confidence import OCRBlock, OCRDocument, OCRPage, OCRWord
from common.config import get_settings
from common.mistral_client import get_client


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def _score(value: Any) -> float | None:
    """Only accept finite unit-interval scores, never guess a percentage scale."""
    if value is None or isinstance(value, bool):
        return None
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    return score if math.isfinite(score) and 0 <= score <= 1 else None


def ocr_document(data: bytes) -> OCRDocument:
    """Preserve page Markdown and its word offsets; blocks only locate citations."""
    if not data:
        raise ValueError("PDF data is empty")
    settings = get_settings()
    encoded = base64.b64encode(data).decode("ascii")
    response = get_client().ocr.process(
        model=settings.mistral_ocr_model,
        document={
            "type": "document_url",
            "document_url": f"data:application/pdf;base64,{encoded}",
        },
        table_format=None,
        include_image_base64=False,
        include_blocks=True,
        confidence_scores_granularity="word",
    )
    pages: list[OCRPage] = []
    for page in _field(response, "pages"):
        index = int(_field(page, "index"))
        markdown = _field(page, "markdown")
        if not isinstance(markdown, str):
            raise ValueError("Mistral OCR page has no markdown text")
        words: list[OCRWord] = []
        scores = _field(page, "confidence_scores")
        for word in _field(scores, "word_confidence_scores") or []:
            text = _field(word, "text")
            start = _field(word, "start_index")
            if (
                not isinstance(text, str) or not text.strip()
                or not isinstance(start, int) or isinstance(start, bool) or start < 0
                or markdown[start:start + len(text)] != text
            ):
                continue
            words.append(OCRWord(text, start, _score(_field(word, "confidence"))))
        blocks: list[OCRBlock] = []
        cursor = 0
        for block_index, block in enumerate(_field(page, "blocks") or []):
            content = _field(block, "content")
            if not isinstance(content, str) or not content.strip():
                continue
            start = markdown.find(content, cursor)
            if start >= 0:
                cursor = start + len(content)
            bounds = {}
            for key in ("top_left_x", "top_left_y", "bottom_right_x", "bottom_right_y"):
                coordinate = _field(block, key)
                if isinstance(coordinate, (int, float)) and not isinstance(coordinate, bool) and math.isfinite(coordinate):
                    bounds[key] = float(coordinate)
            blocks.append(OCRBlock(
                page=index + 1,
                block_id=f"p{index + 1}-b{block_index + 1}",
                content=content,
                start_index=start if start >= 0 else None,
                bounds=bounds,
            ))
        pages.append(OCRPage(index + 1, markdown, blocks, words))
    if not pages:
        raise ValueError("Mistral OCR returned no pages")
    return OCRDocument(pages, _field(response, "model"))


def ocr_pdf(data: bytes) -> list[tuple[int, str]]:
    """Compatibility helper for callers that only need page markdown."""
    return [(page.page, page.markdown) for page in ocr_document(data).pages]
