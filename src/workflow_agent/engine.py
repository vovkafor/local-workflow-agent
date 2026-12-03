"""LangGraph lifecycle plus validated per-record DAGs and a write-ahead ledger."""

import os
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .contracts import Decision, Plan, Proposal, compile_plan, digest
from .models import Router
from .store import Store
from .tools import BrowserTools, HttpTools
from .workflows import WORKFLOWS, proposal


class Lifecycle(TypedDict, total=False):
    run_id: str
    accepted: bool


class Engine:
    def __init__(self, directory: str | Path, site_url: str):
        self.store = Store(directory)
        self.site_url = site_url
        self.connection = sqlite3.connect(self.store.directory / "checkpoints.sqlite", check_same_thread=False)
        saver = SqliteSaver(self.connection)
        graph = StateGraph(Lifecycle)
        graph.add_node("review_plan", self.review_plan)
        graph.add_node("prepare", self.prepare)
        graph.add_node("review_changes", self.review_changes)
        graph.add_node("execute", self.execute)
        graph.add_node("verify", self.verify)
        graph.add_edge(START, "review_plan")
        graph.add_conditional_edges("review_plan", lambda state: "prepare" if state["accepted"] else END)
        graph.add_edge("prepare", "review_changes")
        graph.add_conditional_edges("review_changes", lambda state: "execute" if state["accepted"] else END)
        graph.add_edge("execute", "verify")
        graph.add_edge("verify", END)
        self.graph = graph.compile(checkpointer=saver)

    def close(self) -> None:
        self.connection.close()

    def config(self, rid: str) -> RunnableConfig:
        return {"configurable": {"thread_id": rid}}

    def tools(self, run: dict[str, Any]) -> HttpTools:
        cls = BrowserTools if run["transport"] == "playwright" else HttpTools
        return cls(self.site_url, self.store.key)

    def create(self, task: str, mode: str = "fixture", transport: str = "playwright", strategy: str = "routed") -> dict[str, Any]:
        if transport not in ("playwright", "http-fixture") or not 1 <= len(task.strip()) <= 2000:
            raise ValueError("Invalid task or transport")
        with self.store.worker():
            rid = uuid.uuid4().hex[:12]
            run: dict[str, Any] = {"id": rid, "task": task.strip(), "mode": mode, "transport": transport,
                "strategy": strategy, "stage": "planning", "created_at": time.time(), "nodes": {}, "proposals": [], "verification": []}
            self.store.save(run)
            try:
                router = Router(self.store, mode, strategy)
                with self.tools(run) as tools:
                    inventory = tools.inventory()
                # Planner sees record summaries, not untrusted page instructions.
                summaries = {kind: [{"id": r["id"], "status": r["status"]} for r in records] for kind, records in inventory.items()}
                explicit_ids = set(re.findall(r"\b(?:REQ-\d+|SKU-\d+)\b", task.upper()))
                if explicit_ids:
                    # Literal record IDs in the operator task are an authoritative scope bound.
                    summaries = {kind: [r for r in records if r["id"] in explicit_ids] for kind, records in summaries.items()}
                intent = router.plan(rid, task, summaries)
                if explicit_ids and set(intent.record_ids) != explicit_ids:
                    raise ValueError("Planner scope differs from the explicitly requested record IDs")
                plan = compile_plan(intent, {r["id"] for r in inventory.get(intent.workflow, [])})
                run.update(plan=plan.model_dump(), plan_hash=digest(plan.model_dump()), intent=intent.model_dump(), stage="awaiting_plan")
                self.store.save(run)
                self.graph.invoke({"run_id": rid}, self.config(rid), durability="sync")
            except Exception as exc:
                run = self.store.get(rid)
                run.update(stage="failed", error=str(exc))
                self.store.save(run)
                self.store.event(rid, "error", {"message": str(exc)})
            return self.store.get(rid)

    def advance(self, rid: str, decision: Decision | None = None) -> dict[str, Any]:
        with self.store.worker():
            run = self.store.get(rid)
            config = self.config(rid)
            snapshot = self.graph.get_state(config)
            if not snapshot.next:
                raise ValueError("Run has no pending work")
            has_interrupt = any(t.interrupts for t in snapshot.tasks)
            if has_interrupt:
                if decision is None:
                    raise ValueError("Explicit approval/rejection with the displayed digest is required")
                key = "plan_hash" if snapshot.next == ("review_plan",) else "proposal_hash"
                if decision.digest != run.get(key):
                    raise ValueError("Stale approval digest")
                command: Any = Command(resume=decision.model_dump())
            else:
                if decision is not None:
                    raise ValueError("No approval is pending; use resume")
                command = None
            try:
                self.graph.invoke(command, config, durability="sync")
            except Exception as exc:
                run = self.store.get(rid)
                run.update(stage="blocked", error=str(exc))
                self.store.save(run)
                self.store.event(rid, "error", {"message": str(exc)})
            return self.store.get(rid)

    def fault(self, rid: str, point: str) -> None:
        run = self.store.get(rid)
        if run.get("fault") == point:
            run["fault"] = None
            self.store.save(run)
            self.store.event(rid, "injected_crash", {"point": point, "exit_code": 86})
            os._exit(86)

    def review(self, state: Lifecycle, phase: str) -> Lifecycle:
        rid = state["run_id"]
        run = self.store.get(rid)
        key = "plan_hash" if phase == "plan" else "proposal_hash"
        response = Decision.model_validate(interrupt({"phase": phase, "digest": run[key]}))
        if response.digest != run[key]:
            raise ValueError("Approval does not match the current proposal")
        run[f"{phase}_approval"] = response.model_dump()
        run["stage"] = ("preparing" if phase == "plan" else "executing") if response.approved else "rejected"
        self.store.save(run)
        self.store.event(rid, "approval" if response.approved else "rejection", {"phase": phase, "digest": response.digest})
        self.fault(rid, "after_approval")
        return {"accepted": response.approved}

    def review_plan(self, state: Lifecycle) -> Lifecycle:
        return self.review(state, "plan")

    def review_changes(self, state: Lifecycle) -> Lifecycle:
        return self.review(state, "changes")

    def mark(self, rid: str, node: str, result: Any) -> None:
        run = self.store.get(rid)
        run["nodes"][node] = {"state": "done", "result": result}
        self.store.save(run)
        self.store.event(rid, "node_complete", {"node": node, "result": result})

    def prepare(self, state: Lifecycle) -> Lifecycle:
        rid = state["run_id"]
        self.fault(rid, "before_prepare")
        run = self.store.get(rid)
        if not run.get("plan_approval", {}).get("approved") or run["plan_approval"]["digest"] != digest(run["plan"]):
            raise ValueError("Plan approval required")
        plan = Plan.model_validate(run["plan"])
        router = Router(self.store, run["mode"], run["strategy"])
        proposals = []
        with self.tools(run) as tools:
            for node in plan.nodes:
                if node.tool not in ("observe", "extract", "propose"):
                    continue
                current = self.store.get(rid)
                saved = current["nodes"].get(node.id)
                if saved:
                    if node.tool == "propose":
                        proposals.append(saved["result"])
                    continue
                if not all(dep in current["nodes"] for dep in node.dependencies):
                    raise ValueError("Tool dependency not satisfied")
                if node.tool == "observe":
                    result = tools.observe(plan.workflow, node.record_id)
                else:
                    record = current["nodes"][f"{node.record_id}:observe"]["result"]
                    if node.tool == "extract":
                        result = WORKFLOWS[plan.workflow].extract(router, rid, record)
                        self.fault(rid, "after_extract")
                    else:
                        extracted = current["nodes"][f"{node.record_id}:extract"]["result"]
                        result = proposal(plan.workflow, record, extracted).model_dump()
                        proposals.append(result)
                self.mark(rid, node.id, result)
        run = self.store.get(rid)
        run.update(proposals=proposals, proposal_hash=digest({"plan_hash": run["plan_hash"], "proposals": proposals}), stage="awaiting_changes")
        run.pop("error", None)
        self.store.save(run)
        self.fault(rid, "after_proposals")
        return {}

    def execute(self, state: Lifecycle) -> Lifecycle:
        rid = state["run_id"]
        run = self.store.get(rid)
        expected = digest({"plan_hash": digest(run["plan"]), "proposals": run["proposals"]})
        if run.get("changes_approval") != {"approved": True, "digest": expected}:
            raise ValueError("Exact changes are not approved")
        if run.get("plan_approval") != {"approved": True, "digest": digest(run["plan"])}:
            raise ValueError("Plan approval is stale")
        plan = Plan.model_validate(run["plan"])
        allowed = {n.record_id for n in plan.nodes if n.tool == "write"}
        run["stage"] = "executing"
        self.store.save(run)
        with self.tools(run) as tools:
            for raw in run["proposals"]:
                proposal = Proposal.model_validate(raw)
                if proposal.record_id not in allowed:
                    raise ValueError("Write target is outside the plan")
                if not all(f"{proposal.record_id}:{t}" in self.store.get(rid)["nodes"] for t in ("observe", "extract", "propose")):
                    raise ValueError("Write prerequisites missing")
                payload: dict[str, Any] = {"kind": plan.workflow, "record_id": proposal.record_id, "expected_version": proposal.expected_version,
                    "changes": proposal.changes, "operation_id": digest({"run_id": rid, "proposal": raw})}
                self.store.operation(payload["operation_id"], rid, payload)
                self.fault(rid, "after_operation")
                receipt = tools.receipt(payload["operation_id"])
                if receipt:
                    if receipt["payload_hash"] != digest(payload):
                        raise ValueError("Receipt payload conflict; operator reconciliation required")
                    self.store.event(rid, "reconciled", {"operation_id": payload["operation_id"], "record_id": proposal.record_id})
                else:
                    observed = tools.observe(plan.workflow, proposal.record_id)
                    if observed["version"] != proposal.expected_version or any(observed[k] != v for k, v in proposal.before.items()):
                        raise ValueError("Stale record; reject this run and prepare a new plan")
                    self.fault(rid, "before_write")
                    receipt = tools.write(payload)
                    self.fault(rid, "after_write")
                self.store.commit_operation(payload["operation_id"], receipt)
                self.fault(rid, "after_result")
                self.mark(rid, f"{proposal.record_id}:write", payload)
        return {}

    def verify(self, state: Lifecycle) -> Lifecycle:
        rid = state["run_id"]
        self.fault(rid, "before_verify")
        run = self.store.get(rid)
        results = []
        # Verification uses read-only app API, independent of the browser path.
        tools = HttpTools(self.site_url, self.store.key)
        for proposal in run["proposals"]:
            payload = run["nodes"][f"{proposal['record_id']}:write"]["result"]
            result = tools.verify(run["plan"]["workflow"], payload)
            results.append(result)
            self.mark(rid, f"{proposal['record_id']}:verify", result)
        self.fault(rid, "after_verify")
        run = self.store.get(rid)
        run.update(stage="completed", verification=results, completed_at=time.time())
        run.pop("error", None)
        self.store.save(run)
        self.store.event(rid, "completed", {"verified_records": len(results)})
        return {}
