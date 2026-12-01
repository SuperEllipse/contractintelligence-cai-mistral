"""Background jobs for Mistral agent questions."""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AskJobRunner:
    """Run agent conversations outside proxy-facing request lifetimes."""

    def __init__(
        self,
        worker: Callable[[str, str | None], dict[str, Any]],
        *,
        uploads_dir: Path = Path("uploads"),
        max_workers: int = 4,
    ) -> None:
        self.worker = worker
        self.uploads_dir = uploads_dir
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="agent-ask"
        )
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._futures: dict[str, Future[None]] = {}

    def submit(self, question: str, conversation_id: str | None) -> str:
        job_id = uuid.uuid4().hex
        now = _utc_now()
        job = {
            "job_id": job_id,
            "stage": "answering",
            "created_at": now,
            "updated_at": now,
            "timings": {"answering": {"started_at": now}},
        }
        with self._lock:
            self._jobs[job_id] = job
            self._persist(job)
            self._futures[job_id] = self._executor.submit(
                self._run, job_id, question, conversation_id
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

    def _run(
        self, job_id: str, question: str, conversation_id: str | None
    ) -> None:
        started = time.perf_counter()
        try:
            result = self.worker(question, conversation_id)
        except Exception as exc:
            self._finish(job_id, started, stage="failed", error=str(exc))
        else:
            self._finish(job_id, started, stage="ready", result=result)

    def _finish(
        self,
        job_id: str,
        started: float,
        *,
        stage: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        now = _utc_now()
        with self._lock:
            job = self._jobs[job_id]
            timing = job["timings"]["answering"]
            timing["finished_at"] = now
            timing["seconds"] = round(time.perf_counter() - started, 3)
            job["stage"] = stage
            job["updated_at"] = now
            if result is not None:
                job["result"] = result
            if error is not None:
                job["error"] = error
            self._persist(job)

    def _persist(self, job: dict[str, Any]) -> None:
        path = self.uploads_dir / f"ask-{job['job_id']}.json"
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(job, indent=2, sort_keys=True), encoding="utf-8"
        )
        temporary.replace(path)
