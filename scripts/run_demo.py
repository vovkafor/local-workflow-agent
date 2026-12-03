"""Real browser + real process exit, with operator decisions automated on synthetic data."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from workflow_agent.contracts import Decision
from workflow_agent.engine import Engine
from workflow_agent.models import request_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["fixture", "local"], default="fixture")
    parser.add_argument("--strategy", choices=["routed", "single"], default="routed")
    parser.add_argument("--out", default="reports/demo-fixture.json")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="workflow-demo-") as directory:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        server = subprocess.Popen([sys.executable, "-m", "workflow_agent", "--state", directory, "serve", "--port", str(port)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError(server.stderr.read().decode())
                try:
                    request_json(base + "/api/health", timeout=1)
                    break
                except OSError:
                    time.sleep(.1)
            engine = Engine(directory, base)
            try:
                run = engine.create("Review all service requests and prepare updates for approval.", args.mode, strategy=args.strategy)
                assert run["stage"] == "awaiting_plan", run
                run = engine.advance(run["id"], Decision(approved=True, digest=run["plan_hash"]))
                assert run["stage"] == "awaiting_changes", run
            finally:
                engine.close()
            print("Auto-approving synthetic demo proposals; the interactive console requires operator review.", flush=True)
            crashed = subprocess.run([sys.executable, "-m", "workflow_agent", "--state", directory, "--site", base,
                "advance", run["id"], "--approve", run["proposal_hash"], "--fault", "after_write"], capture_output=True, text=True, timeout=180)
            assert crashed.returncode == 86, crashed.stderr + crashed.stdout
            engine = Engine(directory, base)
            try:
                run = engine.advance(run["id"])
                assert run["stage"] == "completed", run
                run["events"] = engine.store.events(run["id"])
            finally:
                engine.close()
            reconciled = [e for e in run["events"] if e["kind"] == "reconciled"]
            assert reconciled
            assert len(run["verification"]) == 4
            assert all(v["version"] == 2 for v in run["verification"])
            result = {"description": "Real Playwright writes and process exit 86 after site commit; fresh worker reconciles and resumes",
                "mode": args.mode, "transport": "playwright", "automated_approvals": "Synthetic demo only", "run": run}
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(result, indent=2) + "\n")
            print(f"Verified {len(run['verification'])} records; reconciled {len(reconciled)} write. Evidence: {args.out}")
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
