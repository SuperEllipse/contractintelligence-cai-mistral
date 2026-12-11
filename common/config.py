"""Typed application settings loaded from environment variables."""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv


class ConfigurationError(ValueError):
    """Raised when a component's required configuration is missing or invalid."""


def _load_dotenv_fallback() -> None:
    for candidate in (Path("/home/cdsw/.env"), Path.cwd() / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)
            return


_load_dotenv_fallback()


@dataclass(frozen=True)
class Settings:
    impala_host: str | None
    impala_port: int
    impala_http_path: str
    impala_reader_user: str | None
    impala_reader_password: str | None
    impala_writer_user: str | None
    impala_writer_password: str | None
    impala_database: str
    mcp_api_key: str | None
    mcp_public_url: str | None
    mcp_max_rows: int
    mistral_api_key: str | None
    mistral_url: str
    mistral_agent_name: str
    mistral_agent_id: str | None
    mistral_connector_name: str
    mistral_agent_model: str
    mistral_extract_model: str
    mistral_extract_mode: str
    mistral_ocr_model: str
    mistral_ingest_deployment: str | None
    contracts_raw_path: str | None
    ocr_confidence_orange_threshold: float
    ocr_confidence_green_threshold: float


_DEFAULTS = {
    "IMPALA_PORT": "443",
    "IMPALA_HTTP_PATH": "cliservice",
    "IMPALA_DATABASE": "contracts_demo",
    "MCP_MAX_ROWS": "500",
    "MISTRAL_URL": "https://api.mistral.cloudera-applied-ai.com",
    "MISTRAL_AGENT_NAME": "contract-overbilling-analyst",
    "MISTRAL_CONNECTOR_NAME": "contracts_demo_mcp",
    "MISTRAL_AGENT_MODEL": "mistral-large-4",
    "MISTRAL_EXTRACT_MODEL": "mistral-medium-latest",
    "MISTRAL_EXTRACT_MODE": "split",
    "MISTRAL_OCR_MODEL": "mistral-ocr-latest",
    "OCR_CONFIDENCE_ORANGE_THRESHOLD": "0.80",
    "OCR_CONFIDENCE_GREEN_THRESHOLD": "0.95",
}

_REQUIRED = {
    "seed": (
        "IMPALA_HOST",
        "IMPALA_WRITER_USER",
        "IMPALA_WRITER_PASSWORD",
    ),
    "mcp": (
        "IMPALA_HOST",
        "IMPALA_READER_USER",
        "IMPALA_READER_PASSWORD",
        "MCP_API_KEY",
    ),
    "agent": (
        "MISTRAL_API_KEY",
        "MCP_API_KEY",
        "MCP_PUBLIC_URL",
    ),
    "app": (
        "IMPALA_HOST",
        "IMPALA_WRITER_USER",
        "IMPALA_WRITER_PASSWORD",
        "MISTRAL_API_KEY",
        "CONTRACTS_RAW_PATH",
    ),
    "worker": (
        "IMPALA_HOST", "IMPALA_WRITER_USER", "IMPALA_WRITER_PASSWORD",
        "MISTRAL_API_KEY", "CONTRACTS_RAW_PATH", "MISTRAL_INGEST_DEPLOYMENT",
    ),
}


def missing_vars(component: Literal["seed", "mcp", "agent", "app", "worker"]) -> list[str]:
    """Return required variables that are absent for a component."""
    return [name for name in _REQUIRED[component] if not os.getenv(name)]


def _integer(name: str) -> int:
    value = os.getenv(name, _DEFAULTS[name])
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer") from exc
    if parsed <= 0:
        raise ConfigurationError(f"{name} must be greater than zero")
    return parsed


def get_settings() -> Settings:
    """Read all settings; optional values remain ``None``."""
    values: dict[str, object] = {}
    integer_fields = {"impala_port": "IMPALA_PORT", "mcp_max_rows": "MCP_MAX_ROWS"}
    for field in fields(Settings):
        if field.name.startswith("ocr_confidence_"):
            name = field.name.upper()
            try:
                value = float(os.getenv(name, _DEFAULTS[name]))
            except ValueError as exc:
                raise ConfigurationError(f"{name} must be a number between 0 and 1") from exc
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ConfigurationError(f"{name} must be a number between 0 and 1")
            values[field.name] = value
            continue
        if field.name in integer_fields:
            values[field.name] = _integer(integer_fields[field.name])
            continue
        env_name = field.name.upper()
        values[field.name] = os.getenv(env_name, _DEFAULTS.get(env_name)) or None
    settings = Settings(**values)  # type: ignore[arg-type]
    if settings.mistral_ingest_deployment and (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", settings.mistral_ingest_deployment)
        or settings.mistral_ingest_deployment in {".", ".."}
    ):
        raise ConfigurationError("MISTRAL_INGEST_DEPLOYMENT must be a valid deployment name")
    if settings.ocr_confidence_orange_threshold >= settings.ocr_confidence_green_threshold:
        raise ConfigurationError("OCR confidence orange threshold must be below green threshold")
    return settings


def settings_for(
    component: Literal["seed", "mcp", "agent", "app", "worker"],
) -> Settings:
    """Return settings after validating only the named component's needs."""
    missing = missing_vars(component)
    if missing:
        raise ConfigurationError(
            f"Missing required environment variables for {component}: "
            + ", ".join(missing)
        )
    settings = get_settings()
    if component == "mcp" and len(settings.mcp_api_key or "") < 32:
        raise ConfigurationError("MCP_API_KEY must be at least 32 characters")
    if component in {"app", "worker"} and not (settings.contracts_raw_path or "").endswith("/"):
        raise ConfigurationError("CONTRACTS_RAW_PATH must end with '/'")
    if settings.mistral_extract_mode not in {"single", "split"}:
        raise ConfigurationError("MISTRAL_EXTRACT_MODE must be 'single' or 'split'")
    return settings
