"""Run live questions against the Mistral contract analysis agent."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import ConfigurationError, get_settings  # noqa: E402
from common.mistral_client import get_client  # noqa: E402

TABLE_QUESTION = "List the tables you can see"
OVERBILLING_QUESTION = (
    "How much has Meridian Drilling overbilled us against the contract rates?"
)


def _dump(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    if isinstance(value, dict):
        return value
    return {"value": str(value)}


def _outputs(response: Any) -> list[Any]:
    if isinstance(response, dict):
        return list(response.get("outputs", response.get("output", [])))
    return list(getattr(response, "outputs", getattr(response, "output", [])))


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


def print_response(question: str, response: Any) -> tuple[int, str]:
    print(f"\nQUESTION: {question}")
    tool_count = 0
    answers: list[str] = []
    for index, entry in enumerate(_outputs(response), start=1):
        data = _dump(entry)
        entry_type = str(data.get("type", type(entry).__name__))
        name = data.get("name") or data.get("tool_name") or ""
        arguments = data.get("arguments") or {}
        print(f"\nOUTPUT {index}: type={entry_type}" + (f" name={name}" if name else ""))
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        if entry_type == "tool.execution":
            tool_count += 1
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    pass
            sql = arguments.get("query") if isinstance(arguments, dict) else None
            print(f"TOOL CALL: name={name}")
            if sql:
                print(f"SQL: {sql}")
        if entry_type in {"message.output", "message"}:
            content = _text(data.get("content", ""))
            if content:
                answers.append(content)
    answer = answers[-1] if answers else ""
    print("\nAGENT ANSWER (FULL):")
    print(answer or "<no message.output answer>")
    return tool_count, answer


def run_question(client: Any, agent_id: str, question: str) -> tuple[int, str, float]:
    """Run one fresh conversation and report its observable performance."""
    started = time.perf_counter()
    response = client.beta.conversations.start(
        agent_id=agent_id,
        inputs=question,
    )
    elapsed = time.perf_counter() - started
    tool_count, answer = print_response(question, response)
    print(f"METRICS: duration_seconds={elapsed:.3f} tool_calls={tool_count}")
    return tool_count, answer, elapsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--overbilling-only", action="store_true")
    parser.add_argument(
        "--tables-only",
        action="store_true",
        help="ask only the table-list question and require a tool call",
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--require-total", action="store_true")
    parser.add_argument(
        "--question",
        help="ask this question in a fresh conversation instead of the default smoke test",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    settings = get_settings()
    if not settings.mistral_agent_id:
        print("MISTRAL_AGENT_ID is not set", file=sys.stderr)
        return 2
    try:
        client = get_client()
        if args.question:
            for run in range(1, args.repeat + 1):
                if args.repeat > 1:
                    print(f"\n===== CUSTOM RUN {run}/{args.repeat} =====")
                run_question(
                    client,
                    settings.mistral_agent_id,
                    args.question,
                )
            return 0

        table_tool_seen = True
        if not args.overbilling_only:
            table_tool_count, _, _ = run_question(
                client, settings.mistral_agent_id, TABLE_QUESTION
            )
            table_tool_seen = table_tool_count > 0
            if args.tables_only:
                if not table_tool_seen:
                    print(
                        "FAIL: table question produced no tool.execution entry",
                        file=sys.stderr,
                    )
                    return 1
                return 0

        totals_ok = True
        for run in range(1, args.repeat + 1):
            if args.repeat > 1:
                print(f"\n===== OVERBILLING RUN {run}/{args.repeat} =====")
            _, answer, _ = run_question(
                client,
                settings.mistral_agent_id,
                OVERBILLING_QUESTION,
            )
            has_total = "264,300" in answer
            totals_ok = totals_ok and has_total
            print(f"EXPECTED TOTAL: {'PASS' if has_total else 'NOT PRESENT'} (USD 264,300)")

        if not table_tool_seen:
            print("FAIL: table question produced no tool.execution entry", file=sys.stderr)
            return 1
        if args.require_total and not totals_ok:
            print("FAIL: expected total was missing", file=sys.stderr)
            return 1
        if not totals_ok:
            print("WARN: USD 264,300 was not present; the contract may not be loaded")
        return 0
    except (ConfigurationError, OSError, RuntimeError) as exc:
        print(f"Smoke test failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
