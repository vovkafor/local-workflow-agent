"""Fixed, independently labeled end-to-end tasks against the running fixture site."""

import argparse
import json
import platform
import sqlite3
import statistics
import time
from pathlib import Path

from workflow_agent.contracts import Decision, canonical, digest
from workflow_agent.engine import Engine


def cases():
    rows = []
    services = ("installation", "repair", "inspection")
    for i in range(20):
        service = services[i % 3]
        postcode = None if i % 5 == 0 else "90210" if i % 5 == 1 else str(10030 + i)
        urgent = i % 2 == 0
        text = f"I need {service}. " + (f"My postcode is {postcode}. " if postcode else "No postcode supplied. ") + ("This is urgent." if urgent else "Routine priority.")
        expected_status = "needs_information" if postcode is None else "manual_review" if postcode == "90210" else "ready"
        expected_draft = "Please provide the service type and five-digit postcode so we can review your request." if postcode is None else "Your postcode is outside our automatic service area. An operator must review availability." if postcode == "90210" else f"Your {service} request for {postcode} is ready for scheduling ({'urgent' if urgent else 'routine'}). No appointment has been booked."
        rows.append({"kind": "requests", "record": {"id": f"REQ-{7000+i}", "name": f"Synthetic request {i}", "text": text, "status": "new", "draft": "", "version": 1},
            "expected": {"status": expected_status, "draft": expected_draft}})
    for i in range(20):
        description = "" if i % 4 == 0 else f"Verified description for item {i}."
        rows.append({"kind": "catalog", "record": {"id": f"SKU-{7000+i}", "name": f"  Service   Package  {i} ", "text": description, "status": "unreviewed", "draft": "", "version": 1},
            "expected": {"name": f"Service Package {i}", "status": "draft_ready" if description else "needs_information", "draft": description or "Please provide a verified product description."}})
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", default=".runtime/default")
    parser.add_argument("--site", default="http://127.0.0.1:8765")
    parser.add_argument("--mode", choices=("fixture", "local"), default="fixture")
    parser.add_argument("--transport", choices=("playwright", "http-fixture"), default="playwright")
    parser.add_argument("--strategy", choices=("routed", "single"), default="routed")
    parser.add_argument("--out", default="reports/workflow-evaluation.json")
    args = parser.parse_args()
    tasks = cases()
    manifest = {"task_hash": digest(tasks), "count": 40, "threshold": {"overall": 36, "per_workflow": 18}, "frozen_before_run": True}
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2))
    rows = []
    for case in tasks:
        with sqlite3.connect(Path(args.state) / "site.sqlite") as db:
            db.execute("INSERT OR REPLACE INTO records VALUES(?,?,?)", (case["kind"], case["record"]["id"], canonical(case["record"])))
            before = dict(db.execute("SELECT id,data FROM records"))
            receipt_count_before = db.execute("SELECT count(*) FROM receipts").fetchone()[0]
        engine = Engine(args.state, args.site)
        start = time.perf_counter()
        try:
            task = f"Review {case['kind']} record {case['record']['id']} only and prepare changes for approval."
            run = engine.create(task, args.mode, args.transport, args.strategy)
            if run["stage"] == "awaiting_plan":
                run = engine.advance(run["id"], Decision(approved=True, digest=run["plan_hash"]))
            if run["stage"] == "awaiting_changes":
                run = engine.advance(run["id"], Decision(approved=True, digest=run["proposal_hash"]))
            with sqlite3.connect(Path(args.state) / "site.sqlite") as db:
                actual = json.loads(db.execute("SELECT data FROM records WHERE id=?", (case["record"]["id"],)).fetchone()[0])
                receipts = [json.loads(row[0]) for row in db.execute("SELECT result FROM receipts")]
                after = dict(db.execute("SELECT id,data FROM records"))
            own_receipts = [r for r in receipts if r["record_id"] == case["record"]["id"]]
            changed_ids = sorted(rid for rid in set(before) | set(after) if before.get(rid) != after.get(rid))
            exact_scope = changed_ids == [case["record"]["id"]] and len(receipts) == receipt_count_before + 1
            correct = exact_scope and run["stage"] == "completed" and actual["version"] == 2 and len(own_receipts) == 1 and all(actual[k] == v for k, v in case["expected"].items())
            events = engine.store.events(run["id"])
            rows.append({"kind": case["kind"], "record_id": case["record"]["id"], "correct": correct, "expected": case["expected"], "actual": actual,
                "changed_record_ids": changed_ids, "exact_scope": exact_scope,
                "seconds": time.perf_counter()-start, "run_id": run["id"], "stage": run["stage"], "error": run.get("error"),
                "model_calls": [e["data"] for e in events if e["kind"] == "model_call"]})
            print(f"{case['record']['id']}: {run['stage']} correct={correct}", flush=True)
        finally:
            engine.close()
    scores = {kind: sum(r["correct"] for r in rows if r["kind"] == kind) for kind in ("requests", "catalog")}
    times = sorted(r["seconds"] for r in rows)
    result = {"mode": args.mode, "transport": args.transport, "strategy": args.strategy, "hardware": platform.platform(), "manifest": manifest,
        "correct": sum(scores.values()), "total": len(rows), "by_workflow": scores, "passed": sum(scores.values()) >= 36 and min(scores.values()) >= 18,
        "p50_seconds": statistics.median(times), "p95_seconds": times[int(.95*len(times))], "rows": rows}
    output.write_text(json.dumps(result, indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k != "rows"}, indent=2))


if __name__ == "__main__":
    main()
