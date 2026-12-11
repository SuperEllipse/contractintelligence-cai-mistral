"""Proxy-safe client for durable Mistral ingestion executions."""

from __future__ import annotations

import os
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from app.backend.ingest import artifacts
from app.backend.ingest.models import ContractExtraction
from common.config import ConfigurationError, get_settings

LOGGER = logging.getLogger(__name__)

class ApprovalConflict(ValueError):
    """An approval is not ready or conflicts with the accepted approval."""


class IngestWorkflowClient:
    def __init__(self, client: httpx.Client | None = None):
        settings = get_settings()
        if not settings.mistral_ingest_deployment:
            raise ConfigurationError("MISTRAL_INGEST_DEPLOYMENT must identify the ingestion worker deployment")
        if not settings.mistral_api_key:
            raise ConfigurationError("MISTRAL_API_KEY is required for ingestion workflows")
        self.deployment = settings.mistral_ingest_deployment
        self.client = client or httpx.Client(
            base_url=f"{settings.mistral_url.rstrip('/')}/v1/",
            headers={"Authorization": f"Bearer {settings.mistral_api_key}"},
            timeout=10,
        )

    def shutdown(self) -> None:
        self.client.close()

    def submit(self, data: bytes) -> str:
        artifacts.validate_pdf(data)
        upload_id = uuid.uuid4().hex
        target = artifacts.artifact_path(upload_id, ".pdf")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            os.chmod(target, 0o600)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        try:
            response = self.client.post(f"workflows/{artifacts.WORKFLOW_NAME}/execute", json={
                "execution_id": upload_id,
                "deployment_name": self.deployment,
                "input": {"upload_id": upload_id},
                "wait_for_result": False,
            })
            response.raise_for_status()
            if response.json()["execution_id"] != upload_id:
                raise ValueError("Workflow service returned an unexpected execution ID")
        except Exception as exc:
            # Submission may have succeeded remotely; never discard the source on an ambiguous failure.
            raise RuntimeError(f"Could not confirm workflow submission {upload_id}; source retained, check Studio") from exc
        return upload_id

    def _execution(self, job_id: str) -> dict[str, Any] | None:
        if not artifacts.UPLOAD_ID.fullmatch(job_id):
            return None
        response = self.client.get(f"workflows/executions/{job_id}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        execution = response.json()
        if execution.get("workflow_name") != artifacts.WORKFLOW_NAME or execution.get("deployment_name") != self.deployment:
            return None
        return execution

    def get(self, job_id: str) -> dict[str, Any] | None:
        execution = self._execution(job_id)
        if execution is None:
            return None
        status = execution["status"]
        if status == "COMPLETED":
            result = execution.get("result")
            # Workflows SDK v4 wraps a dict entrypoint return in {"result": ...}.
            snapshot = result.get("result") if isinstance(result, dict) else None
            if not isinstance(snapshot, dict) or snapshot.get("stage") not in {"saved", "failed"}:
                raise RuntimeError("Workflow completed without a status snapshot")
        elif status in {"FAILED", "CANCELED", "TIMED_OUT", "TERMINATED"}:
            snapshot = {"stage": "failed", "error": f"Workflow {status.lower()}; inspect its execution in Studio"}
        else:
            snapshot = self._status(job_id)
        if not isinstance(snapshot, dict):
            raise RuntimeError("Workflow status must be a JSON object")
        if snapshot.get("upload_id", job_id) != job_id:
            raise RuntimeError("Workflow artifact identity does not match the execution")
        job = {"job_id": job_id, "created_at": execution.get("start_time"), "timings": {}, **snapshot}
        if snapshot.get("review_available"):
            job["result"] = artifacts.read_json(job_id, ".review.json", snapshot["review_digest"])
        if snapshot.get("stage") == "saved":
            receipt = artifacts.read_json(job_id, ".saved.json")
            job["saved"] = {key: value for key, value in receipt.items() if key != "approval_fingerprint"}
        return job

    def _status(self, job_id: str) -> dict[str, Any]:
        response = self.client.post(f"workflows/executions/{job_id}/queries", json={"name": "get_status"})
        if response.status_code in {404, 409}:
            return {"stage": "queued", "timings": {}}
        response.raise_for_status()
        snapshot = response.json()["result"]
        if not isinstance(snapshot, dict) or snapshot.get("upload_id", job_id) != job_id:
            raise RuntimeError("Workflow returned invalid status or artifact identity")
        return snapshot

    def _pending_review(self, execution: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        job_id = execution["execution_id"]
        metadata = self._execution(job_id)
        if metadata is None:
            return "not_found_or_outside_deployment", None
        if metadata["status"] in {"COMPLETED", "FAILED", "CANCELED", "TIMED_OUT", "TERMINATED"}:
            return metadata["status"].lower(), None
        snapshot = self._status(job_id)
        if snapshot.get("stage") == "queued":
            raise RuntimeError("Workflow status is not yet available")
        if snapshot.get("stage") != "ready":
            return snapshot["stage"], None
        review = artifacts.read_json(job_id, ".review.json", snapshot["review_digest"])
        header = review["extraction"]["header"]
        return "ready", {
            "job_id": job_id,
            "contract_ref": header["contract_ref"],
            "vendor_name": header["vendor_name"],
            "created_at": metadata.get("start_time"),
        }

    def pending_reviews(self, cursor: str | None = None) -> dict[str, Any]:
        params = {
            "workflow_identifier": artifacts.WORKFLOW_NAME,
            "deployment_name": self.deployment,
            "page_size": 5,
            "order": "desc",
        }
        if cursor:
            params["next_page_token"] = cursor
        # The run index may have blank status; use authoritative execution state instead.
        response = self.client.get("workflows/runs", params=params, timeout=5)
        response.raise_for_status()
        page = response.json()
        executions = {
            run["execution_id"]: run for run in page["executions"]
            if isinstance(run.get("execution_id"), str)
            and artifacts.UPLOAD_ID.fullmatch(run["execution_id"])
        }
        reviews = []
        unavailable = 0
        stages: dict[str, int] = {}
        # One small page, checked in parallel, keeps worker queries below proxy timeouts.
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(self._pending_review, run) for run in executions.values()]
            for future in futures:
                try:
                    stage, review = future.result()
                    stages[stage] = stages.get(stage, 0) + 1
                    if review is not None:
                        reviews.append(review)
                except Exception:
                    unavailable += 1
        LOGGER.info(
            "Pending reviews: returned_runs=%d checked_ids=%d ready=%d unavailable=%d deployment=%s",
            len(page["executions"]), len(executions), len(reviews), unavailable, self.deployment,
        )
        return {
            "reviews": reviews,
            "next_cursor": page.get("next_page_token"),
            "unavailable": unavailable,
            "diagnostics": {
                "api_host": self.client.base_url.host,
                "workflow": artifacts.WORKFLOW_NAME,
                "deployment": self.deployment,
                "listed_runs": len(page["executions"]),
                "checked_ids": len(executions),
                "stages": stages,
            },
        }

    def confirm(self, job_id: str, extraction: ContractExtraction) -> dict[str, str]:
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        data = extraction.model_dump(mode="json")
        if job["stage"] == "saved":
            receipt = artifacts.read_json(job_id, ".saved.json")
            if receipt["approval_fingerprint"] != artifacts.approval_fingerprint(data):
                raise ApprovalConflict("This upload was saved with a different approval")
            return {"job_id": job_id, "stage": "saved"}
        if job["stage"] not in {"ready", "publishing"}:
            raise ApprovalConflict(f"Ingestion is {job['stage']!r}, not ready for approval")
        response = self.client.post(f"workflows/executions/{job_id}/updates", json={
            "name": "approve", "input": {"data": data},
        })
        response.raise_for_status()
        result = response.json()["result"]
        if not result["accepted"]:
            raise ApprovalConflict(result.get("error", "Approval rejected"))
        return {"job_id": job_id, "stage": result["stage"]}

    def health(self) -> str:
        response = self.client.get(f"workflows/deployments/{self.deployment}")
        response.raise_for_status()
        if response.json().get("active_worker_count", 0) < 1:
            raise RuntimeError("No active ingestion worker; start contract-ingest-worker")
        self.client.get(f"workflows/{artifacts.WORKFLOW_NAME}").raise_for_status()
        return f"active deployment ({self.deployment})"
