"""Live connectivity checks for Workbench dependencies."""

from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import boto3
import httpx
from botocore.config import Config

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.config import get_settings  # noqa: E402
from common.impala import query  # noqa: E402


def _missing(names: tuple[str, ...]) -> list[str]:
    return [name for name in names if not os.getenv(name)]


def _run(
    label: str,
    required: tuple[str, ...],
    check: Callable[[], str],
) -> bool:
    missing = _missing(required)
    if missing:
        print(f"SKIP {label}: missing {', '.join(missing)}")
        return True
    try:
        detail = check()
    except Exception as exc:  # live diagnostics must continue through all checks
        print(f"FAIL {label}: {type(exc).__name__}: {exc}")
        return False
    print(f"PASS {label}: {detail}")
    return True


def _mistral() -> str:
    settings = get_settings()
    response = httpx.get(
        f"{settings.mistral_url.rstrip('/')}/v1/models",
        headers={"Authorization": f"Bearer {settings.mistral_api_key}"},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    models = {
        item.get("id")
        for item in payload.get("data", [])
        if isinstance(item, dict)
    }
    expected = {
        settings.mistral_extract_model,
        settings.mistral_ocr_model,
        settings.mistral_agent_model,
    }
    absent = sorted(expected - models)
    if absent:
        raise RuntimeError("configured models not available: " + ", ".join(absent))
    return f"{len(models)} models; configured models available"


def _impala(role: str) -> str:
    rows = query("SELECT 1 AS ok", role=role)  # type: ignore[arg-type]
    if not rows or next(iter(rows[0].values()), None) != 1:
        raise RuntimeError(f"unexpected SELECT 1 result: {rows!r}")
    return "SELECT 1"


def _s3() -> str:
    settings = get_settings()
    kwargs: dict[str, Any] = {
        "region_name": settings.aws_default_region,
        "aws_access_key_id": settings.aws_access_key_id,
        "aws_secret_access_key": settings.aws_secret_access_key,
    }
    if settings.s3_endpoint_url:
        kwargs["endpoint_url"] = settings.s3_endpoint_url
        kwargs["config"] = Config(s3={"addressing_style": "path"})
    client = boto3.client("s3", **kwargs)
    client.head_bucket(Bucket=settings.s3_bucket)
    key = f"{settings.s3_prefix.rstrip('/')}/.connectivity-{uuid.uuid4().hex}"
    client.put_object(Bucket=settings.s3_bucket, Key=key, Body=b"connectivity-check")
    try:
        client.delete_object(Bucket=settings.s3_bucket, Key=key)
    except Exception:
        print(f"FAIL S3 cleanup: delete test object {key!r} by hand")
        raise
    return "head bucket and put/delete object"


def _health_url(mcp_url: str) -> str:
    parts = urlsplit(mcp_url)
    path = parts.path
    if path.rstrip("/").endswith("/mcp"):
        path = path.rstrip("/")[:-4] + "/healthz"
    else:
        path = path.rstrip("/") + "/healthz"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _mcp() -> str:
    settings = get_settings()
    response = httpx.get(settings.mcp_public_url, timeout=30)
    if response.status_code != 401:
        raise RuntimeError(
            f"unauthenticated MCP returned {response.status_code}, expected 401"
        )
    health = httpx.get(_health_url(settings.mcp_public_url or ""), timeout=30)
    if health.status_code != 200:
        raise RuntimeError(f"/healthz returned {health.status_code}, expected 200")
    return "unauthenticated request 401; healthz 200"


def main() -> int:
    results = [
        _run(
            "Mistral",
            ("MISTRAL_API_KEY",),
            _mistral,
        ),
        _run(
            "Impala reader",
            ("IMPALA_HOST", "IMPALA_READER_USER", "IMPALA_READER_PASSWORD"),
            lambda: _impala("reader"),
        ),
        _run(
            "Impala writer",
            ("IMPALA_HOST", "IMPALA_WRITER_USER", "IMPALA_WRITER_PASSWORD"),
            lambda: _impala("writer"),
        ),
        _run(
            "S3",
            (
                "S3_BUCKET",
                "AWS_ACCESS_KEY_ID",
                "AWS_SECRET_ACCESS_KEY",
                "AWS_DEFAULT_REGION",
            ),
            _s3,
        ),
    ]
    if os.getenv("MCP_PUBLIC_URL"):
        results.append(_run("MCP", ("MCP_PUBLIC_URL",), _mcp))
    else:
        print("SKIP MCP: missing MCP_PUBLIC_URL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
