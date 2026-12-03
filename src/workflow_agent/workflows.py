"""Business-specific interpretation lives outside the durable executor."""

import re
from typing import Any, Protocol

from .contracts import Proposal
from .models import Router


class WorkflowPack(Protocol):
    def extract(self, router: Router, rid: str, record: dict[str, Any]) -> dict[str, Any]: ...
    def changes(self, record: dict[str, Any], extracted: dict[str, Any]) -> dict[str, str]: ...


class RequestsPack:
    def extract(self, router: Router, rid: str, record: dict[str, Any]) -> dict[str, Any]:
        result = router.extract(rid, record["text"])
        if result.postcode and result.postcode not in re.findall(r"\b\d{5}\b", record["text"]):
            raise ValueError("Extracted postcode has no source evidence")
        cues = {"installation": "install", "repair": "repair", "inspection": "inspect"}
        if result.service and cues[result.service] not in record["text"].lower():
            raise ValueError("Extracted service has no source evidence")
        return result.model_dump()

    def changes(self, record: dict[str, Any], extracted: dict[str, Any]) -> dict[str, str]:
        missing = extracted["service"] is None or extracted["postcode"] is None
        if missing:
            status, draft = "needs_information", "Please provide the service type and five-digit postcode so we can review your request."
        elif not extracted["postcode"].startswith("10"):
            status, draft = "manual_review", "Your postcode is outside our automatic service area. An operator must review availability."
        else:
            status = "ready"
            draft = f"Your {extracted['service']} request for {extracted['postcode']} is ready for scheduling ({extracted['urgency']}). No appointment has been booked."
        return {"status": status, "draft": draft}


class CatalogPack:
    def extract(self, router: Router, rid: str, record: dict[str, Any]) -> dict[str, Any]:
        return {"normalized_name": " ".join(record["name"].split()), "has_description": bool(record["text"].strip())}

    def changes(self, record: dict[str, Any], extracted: dict[str, Any]) -> dict[str, str]:
        return {"name": extracted["normalized_name"], "status": "draft_ready" if extracted["has_description"] else "needs_information",
                "draft": record["text"].strip() if extracted["has_description"] else "Please provide a verified product description."}


WORKFLOWS: dict[str, WorkflowPack] = {"requests": RequestsPack(), "catalog": CatalogPack()}


def proposal(kind: str, record: dict[str, Any], extracted: dict[str, Any]) -> Proposal:
    changes = WORKFLOWS[kind].changes(record, extracted)
    return Proposal(record_id=record["id"], expected_version=record["version"],
        before={k: record[k] for k in changes}, changes=changes,
        evidence={"source_text": record["text"], "extracted": extracted, "policy": "northstar-v1"})
