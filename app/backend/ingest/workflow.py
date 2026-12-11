"""Durable ingestion, analyst approval, and controlled publication."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import mistralai.workflows as workflows
from temporalio.exceptions import ApplicationError

# These modules construct SDK/configuration objects at import; I/O still runs only in activities.
with workflows.workflow.unsafe.imports_passed_through():
    from app.backend.ingest.activities import store_upload, read_contract, extract_contract, publish_contract
    from app.backend.ingest.artifacts import WORKFLOW_NAME, approval_fingerprint
    from app.backend.ingest.models import ContractExtraction, validation_warnings


@workflows.workflow.define(name=WORKFLOW_NAME, execution_timeout=timedelta(days=7))
class ContractIngestionWorkflow:
    def __init__(self):
        self.status: dict[str, Any] = {"stage": "storing", "timings": {}}
        self.approval: dict[str, Any] | None = None
        self.approval_hash: str | None = None

    def _start(self, stage: str) -> None:
        now = workflows.workflow.now().isoformat()
        self.status.update(stage=stage, updated_at=now)
        self.status["timings"][stage] = {"started_at": now}

    def _finish(self, stage: str) -> None:
        now = workflows.workflow.now()
        timing = self.status["timings"][stage]
        timing.update(
            finished_at=now.isoformat(),
            seconds=round((now - datetime.fromisoformat(timing["started_at"])).total_seconds(), 3),
        )

    @workflows.workflow.query(name="get_status")
    def get_status(self) -> dict[str, Any]:
        return self.status

    @workflows.workflow.update(name="approve")
    async def approve(self, data: dict[str, Any]) -> dict[str, Any]:
        extraction = ContractExtraction.model_validate(data)
        problems = validation_warnings(extraction)
        if problems:
            return {"accepted": False, "error": "; ".join(problems)}
        canonical = extraction.model_dump(mode="json")
        fingerprint = approval_fingerprint(canonical)
        if self.approval_hash is not None:
            if self.approval_hash != fingerprint:
                return {"accepted": False, "error": "A different approval was already accepted"}
            return {"accepted": True, "stage": self.status["stage"]}
        if self.status["stage"] != "ready":
            return {"accepted": False, "error": "Contract is not ready for approval"}
        self.approval = canonical
        self.approval_hash = fingerprint
        return {"accepted": True, "stage": "publishing"}

    @workflows.workflow.entrypoint
    async def run(self, upload_id: str) -> dict[str, Any]:
        self.status.update(upload_id=upload_id, created_at=workflows.workflow.now().isoformat())
        try:
            self._start("storing")
            storage_uri = await store_upload(upload_id)
            self._finish("storing")

            self._start("ocr")
            metadata = await read_contract(upload_id)
            self.status.update(metadata)
            self._finish("ocr")

            self._start("extracting")
            review_digest = await extract_contract(upload_id, storage_uri, metadata["ocr_digest"])
            self.status["review_digest"] = review_digest
            self._finish("extracting")
            self.status.update(stage="ready", review_available=True, updated_at=workflows.workflow.now().isoformat())

            await workflows.workflow.wait_condition(lambda: self.approval is not None, timeout=timedelta(days=6))
            self._start("publishing")
            await publish_contract(upload_id, self.approval, review_digest)
            self._finish("publishing")
            self.status.update(stage="saved", updated_at=workflows.workflow.now().isoformat())
            return self.status
        except Exception as exc:
            stage = self.status["stage"]
            self.status.update(stage="failed", error=f"{stage} failed; see workflow execution logs")
            raise ApplicationError(self.status["error"], non_retryable=True) from exc
