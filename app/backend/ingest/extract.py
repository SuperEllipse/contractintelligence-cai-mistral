"""Extract structured contract terms from OCR markdown with Mistral Large."""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from app.backend.ingest.models import ContractExtraction, validation_warnings
from common.config import get_settings
from common.mistral_client import get_client

SYSTEM_PROMPT = """\
You extract oilfield service contract terms into the supplied JSON schema.
Use only the OCR contract text. Preserve contract_ref and service_code exactly as printed.

Rate schedule rules:
- Transcribe every Schedule B service row.
- Emit one RateRow per service code per distinct effective rate period.
- Derive inclusive valid_from and valid_to dates from the contract term and escalation
  clause. Do not apply an escalated rate before its stated effective date.
- If a table has Year 1 and Year 2 rates, emit both periods for every recurring service.
- A one-time lump sum with no Year 2 rate is one row valid for the entire contract term.
- Copy description and unit from the table. Never invent a service code or rate.
- Use the clause that directly governs the rate (for example escalation for escalated
  rows, standby for standby rows, and rates for ordinary rows).

Extract useful clauses with verbatim clause text and the OCR page number. Include clause
types escalation, invoicing, standby, audit_rights, term, and rates when present.
All nested rows must repeat the header contract_ref exactly. Dates are YYYY-MM-DD and
money values are plain decimal numbers. Return JSON only.
"""


def _response_content(response: Any) -> str:
    choice = response.choices[0]
    message = choice.message
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text") or part.get("content")
            else:
                text = getattr(part, "text", None) or getattr(part, "content", None)
            if text:
                parts.append(str(text))
        return "".join(parts)
    raise ValueError("Mistral extraction response has no text content")


def _strip_fence(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        first_newline = text.find("\n")
        if first_newline != -1:
            text = text[first_newline + 1 :]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()


def extract(
    pages: list[tuple[int, str]],
) -> tuple[ContractExtraction, list[str]]:
    """Extract and validate contract terms, retrying one malformed response."""
    if not pages:
        raise ValueError("OCR pages are empty")
    settings = get_settings()
    client = get_client()
    document = "\n\n".join(
        f"--- OCR PAGE {page_number} ---\n{markdown}"
        for page_number, markdown in pages
    )
    user_prompt = "Extract this contract:\n\n" + document
    schema = ContractExtraction.model_json_schema()
    last_error: ValidationError | json.JSONDecodeError | None = None

    for attempt in range(2):
        retry_note = ""
        if last_error is not None:
            retry_note = (
                "\n\nYour previous JSON failed validation. Correct it and return the "
                f"complete extraction. Validation error:\n{last_error}"
            )
        response = client.chat.complete(
            model=settings.mistral_extract_model,
            temperature=0,
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "contract_extraction",
                    "schema": schema,
                    "strict": True,
                },
            },
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt + retry_note},
            ],
        )
        try:
            payload = json.loads(_strip_fence(_response_content(response)))
            extraction = ContractExtraction.model_validate(payload)
            return extraction, validation_warnings(extraction)
        except (ValidationError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt == 1:
                raise ValueError(
                    f"Mistral extraction was invalid after retry: {exc}"
                ) from exc

    raise AssertionError("unreachable")
