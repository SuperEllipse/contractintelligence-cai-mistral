"""Long-lived Cloudera AI Application hosting the Mistral ingestion worker."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
import os

from fastapi import FastAPI
from fastapi.responses import JSONResponse
import uvicorn

from common.config import settings_for

LOGGER = logging.getLogger(__name__)


def report_worker_exit(task: asyncio.Task) -> None:
    if not task.cancelled() and (error := task.exception()) is not None:
        LOGGER.error("Ingestion worker stopped (%s); inspect SDK logs and deployment settings", type(error).__name__)

async def run_worker() -> None:
    settings = settings_for("worker")
    import mistralai.workflows as workflows
    from app.backend.ingest.workflow import ContractIngestionWorkflow

    config = workflows.WorkflowsConfig(worker=workflows.WorkerConfig(
        deployment_name=settings.mistral_ingest_deployment,
        server_url=settings.mistral_url,
        max_concurrent_activities=2,
    ))
    await workflows.run_worker([ContractIngestionWorkflow], config=config)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.worker = asyncio.create_task(run_worker())
    app.state.worker.add_done_callback(report_worker_exit)
    try:
        yield
    finally:
        app.state.worker.cancel()
        await asyncio.gather(app.state.worker, return_exceptions=True)


app = FastAPI(title="Contract ingestion worker", lifespan=lifespan)


@app.get("/")
@app.get("/healthz")
async def health():
    task = app.state.worker
    if task.done():
        return JSONResponse({"status": "stopped", "detail": "Inspect worker logs"}, status_code=503)
    return {"status": "running", "detail": "Check Studio or contract-intel health for registration"}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["CDSW_APP_PORT"]))
