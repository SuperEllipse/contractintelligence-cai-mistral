"""Retry boundaries for ingestion I/O; workflow history contains artifact references."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import timedelta
import fcntl
import hashlib
from typing import Any

import mistralai.workflows as workflows
from temporalio.exceptions import ApplicationError

from app.backend.ingest import artifacts
from app.backend.ingest.confidence import OCRBlock, OCRDocument, OCRPage, OCRWord, build_confidence
from app.backend.ingest.extract import extract
from app.backend.ingest.models import ContractExtraction
from app.backend.ingest.ocr import ocr_document
from app.backend.ingest.storage import store_pdf
from app.backend.ingest.vendors import resolve_vendor_id
from app.backend.ingest.write import save
from common.config import get_settings


async def _io(function, *args):
    try:
        return await asyncio.to_thread(function, *args)
    except (ValueError, FileNotFoundError) as exc:
        raise ApplicationError(str(exc), non_retryable=True) from exc


def _store(upload_id: str) -> str:
    return store_pdf(artifacts.read_pdf(upload_id), upload_id)


@workflows.activity(start_to_close_timeout=timedelta(minutes=5), retry_policy_max_attempts=3)
async def store_upload(upload_id: str) -> str:
    return await _io(_store, upload_id)


def _ocr(upload_id: str) -> dict[str, Any]:
    document = ocr_document(artifacts.read_pdf(upload_id))
    digest = artifacts.write_json(upload_id, ".ocr.json", asdict(document))
    return {"pages": len(document.pages), "ocr_model": document.model, "ocr_digest": digest}


@workflows.activity(start_to_close_timeout=timedelta(minutes=10), retry_policy_max_attempts=3)
async def read_contract(upload_id: str) -> dict[str, Any]:
    return await _io(_ocr, upload_id)


def _extract(upload_id: str, storage_uri: str, ocr_digest: str) -> str:
    data = artifacts.read_json(upload_id, ".ocr.json", ocr_digest)
    document = OCRDocument([
        OCRPage(
            page["page"], page["markdown"],
            [OCRBlock(**block) for block in page["blocks"]],
            [OCRWord(**word) for word in page["words"]],
        ) for page in data["pages"]
    ], data.get("model"))
    extraction, warnings = extract(document)
    extraction, vendor_warnings = resolve_vendor_id(extraction)
    warnings.extend(vendor_warnings)
    confidence = build_confidence(extraction, document)
    if not any(word.confidence is not None for page in document.pages for word in page.words):
        warnings.append("OCR returned no usable aligned word confidence scores; indicators are grey.")
    elif not any(
        item["score"] is not None
        for row in [confidence["header"], *confidence["rates"], *confidence["clauses"]]
        for item in row.values()
    ):
        warnings.append("No extracted fields have verified scored OCR evidence; indicators are grey.")
    return artifacts.write_json(upload_id, ".review.json", {
        "storage_uri": storage_uri,
        "extraction": extraction.model_dump(mode="json"),
        "warnings": warnings,
        "pages": len(document.pages),
        "confidence": confidence,
        "ocr_model": document.model,
        "extraction_model": get_settings().mistral_extract_model,
    })


@workflows.activity(start_to_close_timeout=timedelta(minutes=15), retry_policy_max_attempts=3)
async def extract_contract(upload_id: str, storage_uri: str, ocr_digest: str) -> str:
    return await _io(_extract, upload_id, storage_uri, ocr_digest)


def _publish(upload_id: str, data: dict[str, Any], review_digest: str) -> None:
    extraction = ContractExtraction.model_validate(data)
    fingerprint = artifacts.approval_fingerprint(data)
    contract_key = hashlib.sha256(extraction.header.contract_ref.encode()).hexdigest()
    artifacts.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    with (artifacts.UPLOADS_DIR / f"publish-{contract_key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        receipt = artifacts.artifact_path(upload_id, ".saved.json")
        if receipt.exists():
            existing = artifacts.read_json(upload_id, ".saved.json")
            if existing["approval_fingerprint"] != fingerprint:
                raise ValueError("This upload was already saved with a different approval")
            return
        review = artifacts.read_json(upload_id, ".review.json", review_digest)
        result = save(extraction, review["storage_uri"], review["extraction_model"])
        artifacts.write_json(upload_id, ".saved.json", {
            **result,
            "extraction": result["extraction"].model_dump(mode="json"),
            "approval_fingerprint": fingerprint,
        })


# No automatic retry: the existing three-table DELETE/INSERT sequence is not transactional.
@workflows.activity(start_to_close_timeout=timedelta(minutes=15), retry_policy_max_attempts=1)
async def publish_contract(upload_id: str, data: dict[str, Any], review_digest: str) -> None:
    await _io(_publish, upload_id, data, review_digest)
