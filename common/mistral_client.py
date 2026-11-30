"""Official Mistral SDK client construction."""

from __future__ import annotations

from common.config import ConfigurationError, get_settings

try:
    from mistralai import Mistral
except ImportError:  # pragma: no cover - compatibility with older SDK layouts
    from mistralai.client import Mistral


def get_client() -> Mistral:
    settings = get_settings()
    if not settings.mistral_api_key:
        raise ConfigurationError("Missing required environment variable: MISTRAL_API_KEY")
    return Mistral(
        api_key=settings.mistral_api_key,
        server_url=settings.mistral_url,
    )
