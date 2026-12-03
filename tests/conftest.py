import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from workflow_agent.models import request_json


@pytest.fixture
def site_server(tmp_path: Path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    state = tmp_path / "state"
    base = f"http://127.0.0.1:{port}"
    process = subprocess.Popen([sys.executable, "-m", "workflow_agent", "--state", str(state), "serve", "--port", str(port)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError(process.stderr.read().decode())
            try:
                request_json(base + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("Server not ready")
        yield state, base
    finally:
        process.terminate()
        process.wait(timeout=10)


def invoke(state: Path, base: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "workflow_agent", "--state", str(state), "--site", base, *args],
                          capture_output=True, text=True, timeout=180, env={**os.environ, "LANGGRAPH_STRICT_MSGPACK": "true"})
