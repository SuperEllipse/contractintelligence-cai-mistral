"""Cloudera AI Application launcher for the MCP server."""

from __future__ import annotations

import subprocess
import sys


if __name__ == "__main__":
    subprocess.run(
        [sys.executable, "/home/cdsw/mcp_server/server.py"],
        check=True,
    )
