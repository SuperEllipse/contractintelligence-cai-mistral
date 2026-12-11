"""Project-local artifacts shared by the web app and ingestion workers."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

WORKFLOW_NAME = "contract-ingestion"
UPLOADS_DIR = Path(__file__).resolve().parents[3] / "uploads"
PDF_LIMIT_BYTES = 25 * 1024 * 1024
UPLOAD_ID = re.compile(r"^[a-f0-9]{32}$")


def artifact_path(upload_id: str, suffix: str, digest: str | None = None) -> Path:
    if not isinstance(upload_id, str) or not UPLOAD_ID.fullmatch(upload_id):
        raise ValueError("Invalid ingestion upload ID")
    if suffix not in {".pdf", ".ocr.json", ".review.json", ".saved.json"}:
        raise ValueError("Invalid ingestion artifact type")
    if digest is not None and not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Invalid ingestion artifact digest")
    return UPLOADS_DIR / f"{upload_id}{'.' + digest if digest else ''}{suffix}"


def validate_pdf(data: bytes) -> None:
    if not data.startswith(b"%PDF"):
        raise ValueError("Uploaded file is not a PDF")
    if len(data) > PDF_LIMIT_BYTES:
        raise ValueError("PDF exceeds the 25 MB limit")


def read_pdf(upload_id: str) -> bytes:
    with artifact_path(upload_id, ".pdf").open("rb") as source:
        data = source.read(PDF_LIMIT_BYTES + 1)
    validate_pdf(data)
    return data


def read_json(upload_id: str, suffix: str, digest: str | None = None) -> dict[str, Any]:
    content = artifact_path(upload_id, suffix, digest).read_bytes()
    if digest is not None and hashlib.sha256(content).hexdigest() != digest:
        raise ValueError("Ingestion artifact failed its integrity check")
    result = json.loads(content)
    if not isinstance(result, dict):
        raise ValueError("Ingestion artifact must be a JSON object")
    return result


def write_json(upload_id: str, suffix: str, data: dict[str, Any]) -> str:
    content = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(content.encode()).hexdigest()
    # Checkpoints are content-addressed so a late retry cannot overwrite a reviewed result.
    target = artifact_path(upload_id, suffix, digest if suffix != ".saved.json" else None)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False, encoding="utf-8") as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return digest


def approval_fingerprint(data: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
