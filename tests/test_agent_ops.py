from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from agent.mistral_ops import AgentSpec, ensure_agent
from agent.smoke_test import print_response, run_question

ROOT = Path(__file__).resolve().parents[1]


def _spec() -> AgentSpec:
    return AgentSpec(
        name="contract-overbilling-analyst",
        model="mistral-large-4",
        instructions="Use tools.",
        connector_name="contracts_demo_mcp",
    )


def _client(agents: Mock) -> SimpleNamespace:
    return SimpleNamespace(beta=SimpleNamespace(agents=agents))


def test_existing_agent_is_updated_not_created() -> None:
    agents = Mock()
    agents.list.return_value = [SimpleNamespace(
        id="agent-1", name="contract-overbilling-analyst"
    )]
    agents.update.return_value = SimpleNamespace(id="agent-1")

    agent_id, action = ensure_agent(_client(agents), _spec())

    assert (agent_id, action) == ("agent-1", "updated")
    agents.update.assert_called_once()
    agents.create.assert_not_called()
    assert agents.update.call_args.kwargs["completion_args"] == {"temperature": 0}


def test_missing_agent_is_created() -> None:
    agents = Mock()
    agents.list.return_value = []
    agents.create.return_value = SimpleNamespace(id="agent-2")

    agent_id, action = ensure_agent(_client(agents), _spec())

    assert (agent_id, action) == ("agent-2", "created")
    agents.create.assert_called_once()
    agents.update.assert_not_called()
    assert agents.create.call_args.kwargs["tools"] == [
        {"type": "connector", "connector_id": "contracts_demo_mcp"}
    ]


def test_dry_run_makes_no_sdk_calls() -> None:
    client = Mock()

    agent_id, action = ensure_agent(client, _spec(), dry_run=True)

    assert agent_id is None
    assert action == "would create or update"
    client.assert_not_called()
    assert client.mock_calls == []


def test_duplicate_named_agents_are_rejected() -> None:
    agents = Mock()
    agents.list.return_value = [
        SimpleNamespace(id="agent-1", name="contract-overbilling-analyst"),
        SimpleNamespace(id="agent-2", name="contract-overbilling-analyst"),
    ]

    try:
        ensure_agent(_client(agents), _spec())
    except RuntimeError as exc:
        assert "Found 2 agents" in str(exc)
    else:
        raise AssertionError("duplicate agents were not rejected")
    agents.create.assert_not_called()
    agents.update.assert_not_called()


def test_response_metrics_count_tool_executions(capsys) -> None:
    response = {
        "outputs": [
            {
                "type": "tool.execution",
                "name": "contracts_demo_mcp_execute_query",
                "arguments": {"query": "SELECT 1"},
            },
            {
                "type": "tool.execution",
                "name": "contracts_demo_mcp_execute_query",
                "arguments": {"query": "SELECT 2"},
            },
            {"type": "message.output", "content": "USD 0.00"},
        ]
    }

    tool_count, answer = print_response("Question?", response)

    assert tool_count == 2
    assert answer == "USD 0.00"
    assert "SQL: SELECT 1" in capsys.readouterr().out


def test_run_question_reports_duration_and_tool_count(
    monkeypatch, capsys
) -> None:
    response = {
        "outputs": [
            {
                "type": "tool.execution",
                "name": "contracts_demo_mcp_execute_query",
                "arguments": {"query": "SELECT 1"},
            },
            {"type": "message.output", "content": "Answer"},
        ]
    }
    start = Mock(return_value=response)
    client = SimpleNamespace(
        beta=SimpleNamespace(
            conversations=SimpleNamespace(start=start)
        )
    )
    ticks = iter((10.0, 12.5))
    monkeypatch.setattr(
        "agent.smoke_test.time.perf_counter", lambda: next(ticks)
    )

    tool_count, answer, elapsed = run_question(
        client, "agent-1", "Question?"
    )

    assert (tool_count, answer, elapsed) == (1, "Answer", 2.5)
    assert "duration_seconds=2.500 tool_calls=1" in capsys.readouterr().out
    start.assert_called_once_with(agent_id="agent-1", inputs="Question?")


def test_agent_performance_rules_are_source_of_truth() -> None:
    instructions = (ROOT / "agent" / "instructions.md").read_text(
        encoding="utf-8"
    )
    design = (ROOT / "docs" / "DESIGN.md").read_text(encoding="utf-8")

    assert instructions in design
    assert "at most three execute_query calls" in instructions
    assert "Do not call get_schema for billing" in instructions
    assert "If total positive variance is zero" in instructions
    assert "Never repeat an" in instructions
    assert "equivalent query" in instructions
