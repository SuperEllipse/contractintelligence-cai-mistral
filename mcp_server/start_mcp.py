"""Cloudera AI Application launcher for the MCP server."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


if __name__ == "__main__":
    subprocess.run(
        [sys.executable, str(Path(__file__).with_name("server.py"))],
        check=True,
    )
