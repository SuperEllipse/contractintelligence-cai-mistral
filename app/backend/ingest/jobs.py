"""Background contract-ingestion jobs for the upload API."""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.backend.ingest.confidence import build_confidence
from app.backend.ingest.extract import extract
from app.backend.ingest.ocr import ocr_document
from app.backend.ingest.storage import store_pdf
from app.backend.ingest.vendors import resolve_vendor_id

TERMINAL_STAGES = {"ready", "failed"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class IngestJobRunner:
    """Run bounded ingestion work and expose JSON-safe job snapshots."""

    def __init__(
        self,
        *,
        uploads_dir: Path = Path("uploads"),
        max_workers: int = 2,
    ) -> None:
        self.uploads_dir = uploads_dir
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="contract-ingest",
        )
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._futures: dict[str, Future[None]] = {}

    def submit(self, data: bytes) -> str:
        if not data:
            raise ValueError("PDF data is empty")
        job_id = uuid.uuid4().hex
        now = _utc_now()
        job = {
            "job_id": job_id,
            "stage": "storing",
            "created_at": now,
            "updated_at": now,
            "timings": {"storing": {"started_at": now}},
        }
        with self._lock:
            self._jobs[job_id] = job
            self._persist(job)
            self._futures[job_id] = self._executor.submit(
                self._run, job_id, data
            )
        return job_id

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return json.loads(json.dumps(job)) if job is not None else None

    def wait(self, job_id: str, timeout: float | None = None) -> dict[str, Any]:
        with self._lock:
            future = self._futures.get(job_id)
        if future is None:
            raise KeyError(job_id)
        future.result(timeout=timeout)
        result = self.get(job_id)
        assert result is not None
        return result

    def shutdown(self) -> None:
        self._executor.shutdown(wait=True)

    def _finish_stage(self, job_id: str, stage: str, started: float) -> None:
        now = _utc_now()
        with self._lock:
            job = self._jobs[job_id]
            timing = job["timings"][stage]
            timing["finished_at"] = now
            timing["seconds"] = round(time.perf_counter() - started, 3)
            job["updated_at"] = now
            self._persist(job)

    def _start_stage(self, job_id: str, stage: str) -> float:
        now = _utc_now()
        with self._lock:
            job = self._jobs[job_id]
            job["stage"] = stage
            job["updated_at"] = now
            job["timings"][stage] = {"started_at": now}
            self._persist(job)
        return time.perf_counter()

    def _set_terminal(
        self,
        job_id: str,
        stage: str,
        *,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        assert stage in TERMINAL_STAGES
        now = _utc_now()
        with self._lock:
            job = self._jobs[job_id]
            job["stage"] = stage
            job["updated_at"] = now
            if result is not None:
                job["result"] = result
            if error is not None:
                job["error"] = error
            self._persist(job)

    def _run(self, job_id: str, data: bytes) -> None:
        started = time.perf_counter()
        try:
            storage_uri = store_pdf(data, job_id)
            self._finish_stage(job_id, "storing", started)

            started = self._start_stage(job_id, "ocr")
            document = ocr_document(data)
            self._finish_stage(job_id, "ocr", started)

            started = self._start_stage(job_id, "extracting")
            extraction, warnings = extract(document)
            extraction, vendor_warnings = resolve_vendor_id(extraction)
            warnings.extend(vendor_warnings)
            confidence = build_confidence(extraction, document)
            if not any(
                block.confidence is not None
                for page in document.pages for block in page.blocks
            ):
                warnings.append("OCR returned no usable block confidence scores; indicators are grey.")
            elif not any(
                item["score"] is not None
                for row in [confidence["header"], *confidence["rates"], *confidence["clauses"]]
                for item in row.values()
            ):
                warnings.append("No extracted fields have verified scored OCR evidence; indicators are grey.")
            self._finish_stage(job_id, "extracting", started)

            self._set_terminal(
                job_id,
                "ready",
                result={
                    "storage_uri": storage_uri,
                    "extraction": extraction.model_dump(mode="json"),
                    "warnings": warnings,
                    "pages": len(document.pages),
                    "confidence": confidence,
                    "ocr": asdict(document),
                },
            )
        except Exception as exc:
            current = self.get(job_id)
            if current is not None and current["stage"] not in TERMINAL_STAGES:
                self._finish_stage(job_id, current["stage"], started)
            self._set_terminal(job_id, "failed", error=str(exc))

    def _persist(self, job: dict[str, Any]) -> None:
        path = self.uploads_dir / f"{job['job_id']}.json"
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(job, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(path)
