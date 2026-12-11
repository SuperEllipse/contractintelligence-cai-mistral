"""FastAPI API and static frontend for Contract Intelligence."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.backend.ask_jobs import AskJobRunner
from app.backend.ingest.jobs import ApprovalConflict, IngestWorkflowClient
from app.backend.ingest.models import ContractExtraction
from common.config import get_settings
from common.impala import query
from common.mistral_client import get_client

LOGGER = logging.getLogger(__name__)
# main.py is in app/backend; frontend is its sibling directory under app.
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
PDF_LIMIT_BYTES = 25 * 1024 * 1024

_agent_lock = threading.Lock()
_resolved_agent_id: str | None = None


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=10_000)
    conversation_id: str | None = None


def _dump(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    raw = getattr(value, "raw", None)
    return raw if isinstance(raw, dict) else {}


def _items(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    data = _dump(value)
    return list(data.get("items", data.get("data", [])))


def _outputs(response: Any) -> list[Any]:
    data = _dump(response)
    return list(data.get("outputs", data.get("output", [])))


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_text(item) for item in value)
    data = _dump(value)
    for key in ("text", "content"):
        if key in data:
            return _text(data[key])
    return ""


def _arguments(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    return value


def parse_conversation(response: Any) -> dict[str, Any]:
    """Turn a Mistral conversation response into the stable API shape."""
    answer = ""
    tool_calls: list[dict[str, Any]] = []
    for entry in _outputs(response):
        data = _dump(entry)
        entry_type = str(data.get("type", ""))
        if entry_type == "tool.execution":
            arguments = _arguments(data.get("arguments", {}))
            call = {
                "name": str(data.get("name") or data.get("tool_name") or "tool"),
                "arguments": arguments,
            }
            if isinstance(arguments, dict) and isinstance(
                arguments.get("query"), str
            ):
                call["sql"] = arguments["query"]
            tool_calls.append(call)
        elif entry_type in {"message.output", "message"}:
            content = _text(data.get("content", ""))
            if content:
                answer = content

    response_data = _dump(response)
    conversation_id = (
        response_data.get("conversation_id")
        or response_data.get("id")
        or getattr(response, "conversation_id", None)
        or getattr(response, "id", None)
    )
    if not answer:
        raise RuntimeError("Mistral conversation returned no answer")
    if not conversation_id:
        raise RuntimeError("Mistral conversation returned no conversation id")
    return {
        "answer_markdown": answer,
        "conversation_id": str(conversation_id),
        "tool_calls": tool_calls,
    }


def _find_agent_id() -> str:
    global _resolved_agent_id
    settings = get_settings()
    if settings.mistral_agent_id:
        return settings.mistral_agent_id
    with _agent_lock:
        if _resolved_agent_id:
            return _resolved_agent_id
        matches = [
            item
            for item in _items(
                get_client().beta.agents.list(name=settings.mistral_agent_name)
            )
            if str(_dump(item).get("name", getattr(item, "name", "")))
            == settings.mistral_agent_name
        ]
        if len(matches) != 1:
            raise RuntimeError(
                f"Expected one Mistral agent named {settings.mistral_agent_name!r}; "
                f"found {len(matches)}"
            )
        data = _dump(matches[0])
        agent_id = data.get("id") or getattr(matches[0], "id", None)
        if not agent_id:
            raise RuntimeError("Mistral agent response did not contain an id")
        _resolved_agent_id = str(agent_id)
        return _resolved_agent_id


def ask_agent(request: AskRequest) -> dict[str, Any]:
    client = get_client()
    if request.conversation_id:
        response = client.beta.conversations.append(
            conversation_id=request.conversation_id,
            inputs=request.question,
        )
    else:
        response = client.beta.conversations.start(
            agent_id=_find_agent_id(),
            inputs=request.question,
        )
    return parse_conversation(response)


def _ask_worker(question: str, conversation_id: str | None) -> dict[str, Any]:
    return ask_agent(
        AskRequest(question=question, conversation_id=conversation_id)
    )


def _health_impala() -> str:
    rows = query("SELECT 1 AS ok", role="writer", select_database=False)
    if not rows:
        raise RuntimeError("SELECT 1 returned no rows")
    return "writer SELECT 1"


def _health_mistral() -> str:
    response = get_client().models.list()
    count = len(_items(response))
    return f"{count} models available"


def _health_data_lake() -> str:
    path = get_settings().contracts_raw_path
    if not path:
        raise RuntimeError("CONTRACTS_RAW_PATH is not configured")
    try:
        subprocess.run(
            ["hdfs", "dfs", "-ls", path],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("hdfs not found; enable the Spark add-on") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("hdfs check timed out after 120 seconds") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            f"hdfs check failed with exit code {exc.returncode}"
        ) from exc
    return "path is accessible"


def _health_agent() -> str:
    return f"configured ({_find_agent_id()})"


def _health_ingestion() -> str:
    return app.state.ingest_jobs.health()


def _check_health(name: str, check: Any) -> tuple[str, dict[str, Any]]:
    started = time.perf_counter()
    try:
        detail = check()
        result = {"ok": True, "detail": detail}
    except Exception as exc:
        result = {"ok": False, "detail": str(exc)}
    result["seconds"] = round(time.perf_counter() - started, 3)
    return name, result


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ingest_jobs = IngestWorkflowClient()
    app.state.ask_jobs = AskJobRunner(_ask_worker)
    yield
    app.state.ingest_jobs.shutdown()
    app.state.ask_jobs.shutdown()


app = FastAPI(title="Contract Intelligence", lifespan=lifespan)


@app.get("/api/health")
async def health() -> dict[str, dict[str, Any]]:
    checks = {
        "impala": _health_impala,
        "mistral": _health_mistral,
        "data_lake": _health_data_lake,
        "agent": _health_agent,
        "ingestion": _health_ingestion,
    }
    results = await asyncio.gather(
        *[
            asyncio.to_thread(_check_health, name, check)
            for name, check in checks.items()
        ]
    )
    return dict(results)


@app.get("/api/contracts")
async def contracts() -> list[dict[str, Any]]:
    try:
        return await asyncio.to_thread(
            query,
            "SELECT contract_ref, vendor_name, start_date, end_date, extracted_at "
            "FROM contracts_demo.contracts ORDER BY extracted_at DESC",
            role="writer",
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Impala query failed: {exc}") from exc


@app.get("/api/contracts/pending")
async def pending_reviews(cursor: str | None = None) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(app.state.ingest_jobs.pending_reviews, cursor)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Pending reviews unavailable; check workflow service and worker") from exc


@app.post("/api/contracts/upload", status_code=202)
async def upload_contract(file: UploadFile = File(...)) -> dict[str, str]:
    filename = file.filename or ""
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")
    data = await file.read(PDF_LIMIT_BYTES + 1)
    if len(data) > PDF_LIMIT_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds the 25 MB limit")
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Uploaded file is not a PDF")
    try:
        job_id = await asyncio.to_thread(app.state.ingest_jobs.submit, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"job_id": job_id}


@app.get("/api/contracts/jobs/{job_id}")
async def contract_job(job_id: str) -> dict[str, Any]:
    try:
        job = await asyncio.to_thread(app.state.ingest_jobs.get, job_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Workflow status unavailable; check worker and project artifacts") from exc
    if job is None:
        raise HTTPException(status_code=404, detail="Ingestion job not found")
    return job


@app.post("/api/contracts/{job_id}/confirm", status_code=202)
async def confirm_contract(
    job_id: str, extraction: ContractExtraction
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(
            app.state.ingest_jobs.confirm, job_id, extraction,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Ingestion job not found") from exc
    except ApprovalConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Approval submission failed; retry the same approval or check Studio") from exc


@app.post("/api/ask", status_code=202)
async def ask(request: AskRequest) -> dict[str, str]:
    job_id = app.state.ask_jobs.submit(
        request.question, request.conversation_id
    )
    return {"job_id": job_id}


@app.get("/api/ask/jobs/{job_id}")
async def ask_job(job_id: str) -> dict[str, Any]:
    job = app.state.ask_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Ask job not found")
    return job


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ["CDSW_APP_PORT"]),
        proxy_headers=True,
    )
