"""Read PDF pages with Mistral OCR."""

from __future__ import annotations

import base64
from typing import Any

from common.config import get_settings
from common.mistral_client import get_client


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else getattr(value, name)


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


def ocr_pdf(data: bytes) -> list[tuple[int, str]]:
    """Return one-based page numbers and OCR markdown."""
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
    )
    pages: list[tuple[int, str]] = []
    for page in _field(response, "pages"):
        index = int(_field(page, "index"))
        pages.append((index + 1, _inline_tables(page)))
    if not pages:
        raise ValueError("Mistral OCR returned no pages")
    return pages
