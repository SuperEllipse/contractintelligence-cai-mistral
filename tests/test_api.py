import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient

from app.backend import main
from app.backend.ask_jobs import AskJobRunner
from tests.test_ingest import meridian_payload


def test_frontend_path_points_to_project_directory() -> None:
    root = Path(__file__).resolve().parents[1]
    assert main.FRONTEND == root / "app" / "frontend"
    assert (main.FRONTEND / "index.html").is_file()


class FakeJobs:
    def __init__(self) -> None:
        self.jobs = {}

    def submit(self, data: bytes) -> str:
        assert data.startswith(b"%PDF")
        self.jobs["job-1"] = {
            "job_id": "job-1",
            "stage": "ready",
            "timings": {"storing": {"seconds": 1.2}},
            "result": {
                "storage_uri": "s3a://raw/job-1.pdf",
                "extraction": meridian_payload(),
                "warnings": [],
                "pages": 7,
            },
        }
        return "job-1"

    def get(self, job_id: str):
        return self.jobs.get(job_id)

    def shutdown(self) -> None:
        pass


class FakeAskJobs:
    def __init__(self) -> None:
        self.jobs = {}

    def submit(self, question: str, conversation_id: str | None) -> str:
        self.jobs["ask-1"] = {
            "job_id": "ask-1",
            "stage": "ready",
            "timings": {"answering": {"seconds": 2.5}},
            "result": main._ask_worker(question, conversation_id),
        }
        return "ask-1"

    def get(self, job_id: str):
        return self.jobs.get(job_id)

    def shutdown(self) -> None:
        pass


def client(monkeypatch):
    jobs = FakeJobs()
    monkeypatch.setattr(main, "IngestJobRunner", lambda: jobs)
    monkeypatch.setattr(main, "AskJobRunner", lambda worker: FakeAskJobs())
    return TestClient(main.app), jobs


def test_health_shape_and_failures_do_not_crash(monkeypatch) -> None:
    monkeypatch.setattr(main, "_health_impala", lambda: "ok")
    monkeypatch.setattr(
        main, "_health_mistral", Mock(side_effect=RuntimeError("unavailable"))
    )
    monkeypatch.setattr(main, "_health_data_lake", lambda: "ok")
    monkeypatch.setattr(main, "_health_agent", lambda: "ok")
    test_client, _ = client(monkeypatch)

    with test_client:
        response = test_client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"impala", "mistral", "data_lake", "agent"}
    assert body["impala"]["ok"] is True
    assert body["mistral"]["ok"] is False
    assert body["mistral"]["detail"] == "unavailable"
    assert all("seconds" in item for item in body.values())


def test_upload_poll_and_confirm(monkeypatch) -> None:
    test_client, _ = client(monkeypatch)
    saved = {
        "rows_written": {
            "contracts": 1,
            "contract_rate_schedule": 9,
            "contract_clauses": 1,
        },
        "extraction": main.ContractExtraction.model_validate(meridian_payload()),
        "warnings": [],
    }
    save = Mock(return_value=saved)
    monkeypatch.setattr(main, "save", save)

    with test_client:
        upload = test_client.post(
            "/api/contracts/upload",
            files={"file": ("contract.pdf", b"%PDF-1.4 content", "application/pdf")},
        )
        job = test_client.get("/api/contracts/jobs/job-1")
        confirmed = test_client.post(
            "/api/contracts/job-1/confirm", json=meridian_payload()
        )

    assert upload.status_code == 202
    assert upload.json() == {"job_id": "job-1"}
    assert job.json()["stage"] == "ready"
    assert confirmed.status_code == 200
    assert confirmed.json()["rows_written"]["contract_rate_schedule"] == 9
    assert save.call_args.args[1] == "s3a://raw/job-1.pdf"


def test_upload_rejects_non_pdf(monkeypatch) -> None:
    test_client, _ = client(monkeypatch)
    with test_client:
        response = test_client.post(
            "/api/contracts/upload",
            files={"file": ("contract.txt", b"not a pdf", "text/plain")},
        )
    assert response.status_code == 400


def test_ask_start_builds_answer_and_tool_sql(monkeypatch) -> None:
    response = {
        "conversation_id": "conv-1",
        "outputs": [
            {
                "type": "tool.execution",
                "name": "contracts_demo_mcp_execute_query",
                "arguments": json.dumps(
                    {"query": "SELECT SUM(variance_amount) FROM variance"}
                ),
            },
            {"type": "message.output", "content": [{"text": "USD 264,300"}]},
        ],
    }
    start = Mock(return_value=response)
    conversations = SimpleNamespace(start=start, append=Mock())
    monkeypatch.setattr(
        main,
        "get_client",
        lambda: SimpleNamespace(beta=SimpleNamespace(conversations=conversations)),
    )
    monkeypatch.setattr(main, "_find_agent_id", lambda: "agent-1")
    test_client, _ = client(monkeypatch)

    with test_client:
        submitted = test_client.post("/api/ask", json={"question": "How much?"})
        result = test_client.get(
            f"/api/ask/jobs/{submitted.json()['job_id']}"
        )

    assert submitted.status_code == 202
    body = result.json()["result"]
    assert body["answer_markdown"] == "USD 264,300"
    assert body["conversation_id"] == "conv-1"
    assert body["tool_calls"] == [
        {
            "name": "contracts_demo_mcp_execute_query",
            "arguments": {
                "query": "SELECT SUM(variance_amount) FROM variance"
            },
            "sql": "SELECT SUM(variance_amount) FROM variance",
        }
    ]
    assert result.json()["timings"]["answering"]["seconds"] == 2.5
    start.assert_called_once_with(agent_id="agent-1", inputs="How much?")


def test_ask_follow_up_appends_to_conversation(monkeypatch) -> None:
    response = {
        "conversation_id": "conv-1",
        "outputs": [
            {"type": "message.output", "content": "Clause 12 permits recovery."}
        ],
    }
    append = Mock(return_value=response)
    conversations = SimpleNamespace(start=Mock(), append=append)
    monkeypatch.setattr(
        main,
        "get_client",
        lambda: SimpleNamespace(beta=SimpleNamespace(conversations=conversations)),
    )
    test_client, _ = client(monkeypatch)

    with test_client:
        submitted = test_client.post(
            "/api/ask",
            json={"question": "Which clause?", "conversation_id": "conv-1"},
        )
        result = test_client.get(
            f"/api/ask/jobs/{submitted.json()['job_id']}"
        )

    assert result.status_code == 200
    assert result.json()["result"]["answer_markdown"].startswith("Clause 12")
    append.assert_called_once_with(
        conversation_id="conv-1", inputs="Which clause?"
    )


def test_ask_job_runner_persists_result_and_failure(tmp_path) -> None:
    runner = AskJobRunner(
        lambda question, conversation_id: {
            "answer_markdown": question,
            "conversation_id": conversation_id or "new",
            "tool_calls": [],
        },
        uploads_dir=tmp_path,
        max_workers=1,
    )
    try:
        job_id = runner.submit("answer", None)
        job = runner.wait(job_id, timeout=5)
    finally:
        runner.shutdown()

    assert job["stage"] == "ready"
    assert job["result"]["answer_markdown"] == "answer"
    assert job["timings"]["answering"]["seconds"] >= 0
    assert (tmp_path / f"ask-{job_id}.json").is_file()

    def fail(question, conversation_id):
        raise RuntimeError("agent unavailable")

    failed_runner = AskJobRunner(fail, uploads_dir=tmp_path, max_workers=1)
    try:
        failed_id = failed_runner.submit("question", None)
        failed = failed_runner.wait(failed_id, timeout=5)
    finally:
        failed_runner.shutdown()
    assert failed["stage"] == "failed"
    assert failed["error"] == "agent unavailable"
