"""Store source PDFs in the Ranger-governed data lake."""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

from common.config import settings_for

_SAFE_KEY = re.compile(r"[^A-Za-z0-9._-]+")
_directory_ready: set[str] = set()


class StorageError(RuntimeError):
    """The PDF could not be written to the configured data-lake path."""


def storage_key(key_hint: str) -> str:
    """Turn a contract reference or upload id into a safe PDF filename."""
    key = _SAFE_KEY.sub("-", key_hint.strip()).strip(".-")
    if not key:
        raise ValueError("key_hint must contain a filename-safe character")
    if key.lower().endswith(".pdf"):
        key = key[:-4]
    return f"{key}.pdf"


def _hdfs(args: list[str]) -> None:
    try:
        subprocess.run(
            ["hdfs", "dfs", *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise StorageError(
            "hdfs client not found; enable the Cloudera AI Spark add-on"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise StorageError("hdfs command timed out after 120 seconds") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        hint = (
            " Check Ranger/IDBroker write permission for CONTRACTS_RAW_PATH."
            if "permission" in detail.lower() or "denied" in detail.lower()
            else ""
        )
        raise StorageError(
            f"hdfs command failed with exit code {exc.returncode}.{hint}"
        ) from exc


def _ensure_directory(path: str) -> None:
    if path not in _directory_ready:
        _hdfs(["-mkdir", "-p", path])
        _directory_ready.add(path)


def store_pdf(data: bytes, key_hint: str) -> str:
    """Write one PDF with one ``hdfs dfs -put`` and return its storage URI."""
    if not data:
        raise ValueError("PDF data is empty")
    settings = settings_for("app")
    base = settings.contracts_raw_path
    assert base is not None
    _ensure_directory(base)
    uri = base + storage_key(key_hint)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
            handle.write(data)
            temporary = Path(handle.name)
        _hdfs(["-put", "-f", str(temporary), uri])
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return uri
