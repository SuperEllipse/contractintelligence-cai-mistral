"""Cloudera AI launcher: run workflow orchestration outside the notebook event loop."""

import subprocess
import sys


if __name__ == "__main__":
    subprocess.run([sys.executable, "-m", "app.backend.ingest.worker"], check=True)
