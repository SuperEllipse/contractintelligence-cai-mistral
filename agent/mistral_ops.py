"""Small compatibility wrapper around the Mistral beta agent APIs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AgentSpec:
    name: str
    model: str
    instructions: str
    connector_name: str

    def payload(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "model": self.model,
            "instructions": self.instructions,
            "tools": [{"type": "connector", "connector_id": self.connector_name}],
            "completion_args": {"temperature": 0},
        }


def _items(response: Any) -> list[Any]:
    if isinstance(response, list):
        return response
    if isinstance(response, dict):
        return list(
            response.get(
                "items",
                response.get("data", response.get("credentials", [])),
            )
        )
    return list(
        getattr(
            response,
            "items",
            getattr(response, "data", getattr(response, "credentials", [])),
        )
    )


def _value(item: Any, field: str) -> Any:
    if isinstance(item, dict):
        if field in item:
            return item[field]
        raw = item.get("raw")
        return raw.get(field) if isinstance(raw, dict) else None
    value = getattr(item, field, None)
    if value is not None:
        return value
    raw = getattr(item, "raw", None)
    return raw.get(field) if isinstance(raw, dict) else None


def ensure_agent(client: Any, spec: AgentSpec, *, dry_run: bool = False) -> tuple[str | None, str]:
    """Create or update exactly one named agent, returning its id and action."""
    if dry_run:
        return None, "would create or update"

    matches = [
        agent for agent in _items(client.beta.agents.list(name=spec.name))
        if _value(agent, "name") == spec.name
    ]
    if len(matches) > 1:
        raise RuntimeError(
            f"Found {len(matches)} agents named {spec.name!r}; refusing to create another"
        )

    payload = spec.payload()
    if matches:
        agent_id = str(_value(matches[0], "id"))
        result = client.beta.agents.update(agent_id=agent_id, **payload)
        return str(_value(result, "id") or agent_id), "updated"

    result = client.beta.agents.create(**payload)
    agent_id = _value(result, "id")
    if not agent_id:
        raise RuntimeError("Mistral create response did not contain an agent id")
    return str(agent_id), "created"


def register_connector(
    client: Any,
    *,
    name: str,
    server: str,
    api_key: str,
) -> list[str]:
    """Create the MCP connector when absent, set its default header, and list tools."""
    connectors = client.beta.connectors
    matches = [
        item for item in _items(connectors.list(page_size=100))
        if _value(item, "name") == name
    ]
    if len(matches) > 1:
        raise RuntimeError(f"Found {len(matches)} connectors named {name!r}")

    if matches:
        connector_id = str(_value(matches[0], "id"))
    else:
        created = connectors.create(
            request={
                "protocol": "mcp",
                "name": name,
                "title": name,
                "description": "Cloudera Iceberg data for contract analysis",
                "server": server,
                "visibility": "shared_workspace",
                "auth_methods": [{
                    "method_type": "none",
                    "headers": [{
                        "name": "Authorization",
                        "is_required": True,
                        "is_secret": True,
                    }],
                }],
            }
        )
        connector_id = str(_value(created, "id"))

    credential_name = f"{name}_default"
    credentials = {"headers": {"Authorization": f"Bearer {api_key}"}}
    existing = connectors.list_workspace_credentials(
        connector_id_or_name=connector_id,
        fetch_default=True,
    )
    existing_names = {_value(item, "name") for item in _items(existing)}
    method = connectors.update_credentials if credential_name in existing_names else connectors.create_credentials
    method(
        connector_id_or_name=connector_id,
        consumer_scope="workspace",
        name=credential_name,
        title=f"{name} default credential",
        is_default=True,
        credentials=credentials,
    )
    tools_response = connectors.list_tools(
        connector_id_or_name=connector_id,
        refresh=True,
        credentials_name=credential_name,
    )
    return [str(_value(tool, "name")) for tool in _items(tools_response)]
