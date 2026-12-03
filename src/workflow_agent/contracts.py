"""Untrusted model output is data, never executable code."""

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Tool = Literal["observe", "extract", "propose", "write", "verify"]


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Intent(Strict):
    workflow: Literal["requests", "catalog", "unsupported"]
    record_ids: list[str] = Field(max_length=12)
    reason: str = Field(max_length=500)


class Extraction(Strict):
    service: Literal["installation", "repair", "inspection"] | None
    postcode: str | None = Field(pattern=r"^\d{5}$")
    urgency: Literal["routine", "urgent"]
    needs_clarification: bool


class Node(Strict):
    id: str
    tool: Tool
    record_id: str
    dependencies: list[str]


class Plan(Strict):
    workflow: Literal["requests", "catalog"]
    nodes: list[Node] = Field(min_length=5, max_length=60)

    @model_validator(mode="after")
    def validate_graph(self) -> "Plan":
        by_id = {n.id: n for n in self.nodes}
        if len(by_id) != len(self.nodes):
            raise ValueError("Duplicate node ID")
        done: set[str] = set()
        pending = list(self.nodes)
        while pending:
            ready = [n for n in pending if set(n.dependencies) <= done]
            if not ready:
                raise ValueError("Cycle or missing dependency")
            for node in ready:
                done.add(node.id)
                pending.remove(node)
        chain: tuple[Tool, ...] = ("observe", "extract", "propose", "write", "verify")
        records = {n.record_id for n in self.nodes}
        for rid in records:
            branch = [n for n in self.nodes if n.record_id == rid]
            if len(branch) != len(chain) or {n.tool for n in branch} != set(chain):
                raise ValueError("Every record needs one complete tool chain")
            tools = {n.tool: n for n in branch}
            for i, tool in enumerate(chain):
                expected = [] if i == 0 else [tools[chain[i - 1]].id]
                if tools[tool].dependencies != expected:
                    raise ValueError("Invalid typed tool dependency")
        return self


def compile_plan(intent: Intent, available: set[str]) -> Plan:
    if intent.workflow == "unsupported" or not intent.record_ids:
        raise ValueError("Unsupported or ambiguous task; clarify the goal")
    if len(set(intent.record_ids)) != len(intent.record_ids):
        raise ValueError("Duplicate record selection")
    if not set(intent.record_ids) <= available:
        raise ValueError("Planner selected an unavailable record")
    nodes = []
    for rid in intent.record_ids:
        previous = None
        for tool in ("observe", "extract", "propose", "write", "verify"):
            nid = f"{rid}:{tool}"
            nodes.append(Node(id=nid, tool=tool, record_id=rid,
                              dependencies=[previous] if previous else []))
            previous = nid
    return Plan(workflow=intent.workflow, nodes=nodes)


class Proposal(Strict):
    record_id: str
    expected_version: int = Field(ge=1)
    before: dict[str, Any]
    changes: dict[str, str]
    evidence: dict[str, Any]


class Decision(Strict):
    approved: bool
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
