"""Read PDF pages with Mistral OCR."""

from __future__ import annotations

import base64
import math
from typing import Any

from app.backend.ingest.confidence import OCRBlock, OCRDocument, OCRPage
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


def _inline_tables(page: Any) -> str:
    markdown = str(_field(page, "markdown"))
    for table in _field(page, "tables") or []:
        table_id = str(_field(table, "id"))
        content = str(_field(table, "content"))
        link = f"[{table_id}]({table_id})"
        if link in markdown:
            markdown = markdown.replace(link, content)
        elif content not in markdown:
            markdown += f"\n\n{content}"
    return markdown


def ocr_document(data: bytes) -> OCRDocument:
    """Return OCR text, source blocks, bounds, and recognition confidence."""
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
        table_format="markdown",
        include_image_base64=False,
        include_blocks=True,
        confidence_scores_granularity="block",
    )
    pages: list[OCRPage] = []
    for page in _field(response, "pages"):
        index = int(_field(page, "index"))
        blocks: list[OCRBlock] = []
        for block_index, block in enumerate(_field(page, "blocks") or []):
            content = _field(block, "content")
            if not isinstance(content, str) or not content.strip():
                continue
            scores = _field(block, "confidence_scores")
            bounds = {}
            for key in ("top_left_x", "top_left_y", "bottom_right_x", "bottom_right_y"):
                coordinate = _field(block, key)
                if isinstance(coordinate, (int, float)) and math.isfinite(coordinate):
                    bounds[key] = float(coordinate)
            blocks.append(OCRBlock(
                page=index + 1,
                block_id=f"p{index + 1}-b{block_index + 1}",
                content=content,
                confidence=_score(_field(scores, "average_content_confidence_score")),
                minimum_confidence=_score(_field(scores, "minimum_content_confidence_score")),
                bounds=bounds,
            ))
        pages.append(OCRPage(index + 1, _inline_tables(page), blocks))
    if not pages:
        raise ValueError("Mistral OCR returned no pages")
    return OCRDocument(pages, _field(response, "model"))


def ocr_pdf(data: bytes) -> list[tuple[int, str]]:
    """Compatibility helper for callers that only need page markdown."""
    return [(page.page, page.markdown) for page in ocr_document(data).pages]
