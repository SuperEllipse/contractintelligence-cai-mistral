"""Cloudera AI launcher for the Contract Intelligence web application."""

from __future__ import annotations

import subprocess
import sys


if __name__ == "__main__":
    subprocess.run(
        [sys.executable, "-m", "app.backend.main"],
        check=True,
    )
