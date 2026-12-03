import json
import sqlite3

import pytest

from workflow_agent.contracts import Decision, digest
from workflow_agent.engine import Engine
from workflow_agent.site import Site, ticket
from conftest import invoke


def create(state, base, workflow="requests", transport="http-fixture"):
    engine = Engine(state, base)
    try:
        result = engine.create(f"Review all {workflow}", transport=transport)
        assert result["stage"] == "awaiting_plan", result
        return result
    finally:
        engine.close()


def advance(state, base, rid, approved=True):
    engine = Engine(state, base)
    try:
        run = engine.store.get(rid)
        snapshot = engine.graph.get_state(engine.config(rid))
        key = "plan_hash" if snapshot.next == ("review_plan",) else "proposal_hash"
        decision = Decision(approved=approved, digest=run[key]) if any(t.interrupts for t in snapshot.tasks) else None
        return engine.advance(rid, decision)
    finally:
        engine.close()


@pytest.mark.parametrize("workflow", ["requests", "catalog"])
def test_two_workflows_and_independent_verification(site_server, workflow):
    state, base = site_server
    run = create(state, base, workflow)
    run = advance(state, base, run["id"])
    assert run["stage"] == "awaiting_changes", run
    engine = Engine(state, base)
    site = Site(state, engine.store.key)
    assert all(r["version"] == 1 for r in site.records(workflow))
    engine.close()
    run = advance(state, base, run["id"])
    assert run["stage"] == "completed", run
    assert all(r["version"] == 2 for r in site.records(workflow))
    assert len(run["verification"]) == len(site.records(workflow))


@pytest.mark.parametrize("phase", ["plan", "changes"])
def test_rejection_never_mutates_site(site_server, phase):
    state, base = site_server
    run = create(state, base)
    if phase == "changes":
        run = advance(state, base, run["id"])
    run = advance(state, base, run["id"], approved=False)
    assert run["stage"] == "rejected"
    with sqlite3.connect(state / "site.sqlite") as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0


def test_stale_approval_is_rejected(site_server):
    state, base = site_server
    run = create(state, base)
    engine = Engine(state, base)
    try:
        with pytest.raises(ValueError, match="Stale approval"):
            engine.advance(run["id"], Decision(approved=True, digest="0" * 64))
    finally:
        engine.close()


def test_changed_record_blocks_commit(site_server):
    state, base = site_server
    run = create(state, base)
    run = advance(state, base, run["id"])
    engine = Engine(state, base)
    site = Site(state, engine.store.key)
    p = {"kind": "requests", "record_id": "REQ-1041", "expected_version": 1,
         "changes": {"status": "changed-by-another-operator"}, "operation_id": "outside-update"}
    site.apply(p, ticket(engine.store.key, p))
    engine.close()
    run = advance(state, base, run["id"])
    assert run["stage"] == "blocked" and "Stale record" in run["error"]
    with site.connect() as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_signed_write_idempotency_and_conflict(site_server):
    state, base = site_server
    engine = Engine(state, base)
    try:
        site = Site(state, engine.store.key)
        p = {"kind": "requests", "record_id": "REQ-1041", "expected_version": 1,
             "changes": {"status": "ready"}, "operation_id": "same-operation"}
        first = site.apply(p, ticket(engine.store.key, p))
        assert site.apply(p, ticket(engine.store.key, p)) == first
        p["changes"] = {"status": "other"}
        with pytest.raises(ValueError, match="conflict"):
            site.apply(p, ticket(engine.store.key, p))
        with pytest.raises(ValueError, match="authorization"):
            site.apply(p, "wrong")
    finally:
        engine.close()


POINTS = ["before_prepare", "after_approval", "after_extract", "after_proposals", "after_operation", "before_write", "after_write", "after_result", "before_verify", "after_verify"]


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize("repeat", range(2))
def test_real_process_crash_and_resume(site_server, point, repeat):
    state, base = site_server
    run = create(state, base)
    rid = run["id"]
    if point not in POINTS[:4]:
        run = advance(state, base, rid)
    key = "plan_hash" if point in POINTS[:4] else "proposal_hash"
    result = invoke(state, base, "advance", rid, "--approve", run[key], "--fault", point)
    assert result.returncode == 86, result.stderr + result.stdout
    for _ in range(4):
        run = advance(state, base, rid)
        if run["stage"] == "completed":
            break
    assert run["stage"] == "completed", run
    with sqlite3.connect(state / "site.sqlite") as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 4
        assert all(json.loads(row[0])["version"] == 2 for row in db.execute("SELECT data FROM records WHERE kind='requests'"))


@pytest.mark.browser
def test_browser_writes_and_recovery(site_server):
    state, base = site_server
    run = create(state, base, transport="playwright")
    run = advance(state, base, run["id"])
    assert run["stage"] == "awaiting_changes", run
    result = invoke(state, base, "advance", run["id"], "--approve", run["proposal_hash"], "--fault", "after_write")
    assert result.returncode == 86, result.stderr
    run = advance(state, base, run["id"])
    assert run["stage"] == "completed", run
    engine = Engine(state, base)
    try:
        assert any(e["kind"] == "reconciled" for e in engine.store.events(run["id"]))
    finally:
        engine.close()
