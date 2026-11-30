"""Create or update the contract analysis agent in Mistral Studio."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.mistral_ops import AgentSpec, ensure_agent, register_connector  # noqa: E402
from common.config import ConfigurationError, settings_for  # noqa: E402
from common.mistral_client import get_client  # noqa: E402

MANUAL_STEPS = """Register the connector manually in Mistral Studio:
1. Open Studio -> Connectors and create a custom MCP connector.
2. Name it with MISTRAL_CONNECTOR_NAME and set URL to MCP_PUBLIC_URL.
3. Add header Authorization: Bearer <MCP_API_KEY> (do not paste the angle brackets).
4. Make it available to the workspace and confirm get_schema and execute_query appear."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--register-connector", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        settings = settings_for("agent")
        instructions = (ROOT / "agent" / "instructions.md").read_text(encoding="utf-8")
        spec = AgentSpec(
            name=settings.mistral_agent_name,
            model=settings.mistral_agent_model,
            instructions=instructions,
            connector_name=settings.mistral_connector_name,
        )

        if args.dry_run:
            _, action = ensure_agent(None, spec, dry_run=True)
            print(
                f"DRY RUN: {action} agent {spec.name!r} with model {spec.model!r} "
                f"and connector {spec.connector_name!r}"
            )
            if args.register_connector:
                print(
                    f"DRY RUN: would ensure connector {settings.mistral_connector_name!r} "
                    f"at {settings.mcp_public_url} and set its default credential"
                )
            return 0

        client = get_client()
        if args.register_connector:
            try:
                tools = register_connector(
                    client,
                    name=settings.mistral_connector_name,
                    server=settings.mcp_public_url or "",
                    api_key=settings.mcp_api_key or "",
                )
            except Exception as exc:
                print(f"Connector registration failed: {exc}", file=sys.stderr)
                print(MANUAL_STEPS, file=sys.stderr)
                return 2
            print("Connector tools: " + ", ".join(tools))

        agent_id, action = ensure_agent(client, spec)
        print(f"Agent {action}: {spec.name}")
        print(f"MISTRAL_AGENT_ID={agent_id}")
        return 0
    except (ConfigurationError, OSError, RuntimeError) as exc:
        print(f"Agent setup failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
