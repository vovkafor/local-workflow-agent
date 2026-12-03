"""Fictional Northstar Operations application; mutations have durable receipts."""

import hashlib
import hmac
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .contracts import canonical, digest

REQUESTS = [
    {"id": "REQ-1041", "name": "Fixture A", "text": "Please install a new unit at postcode 10012. This is urgent.", "status": "new", "draft": ""},
    {"id": "REQ-1042", "name": "Fixture B", "text": "I need a routine inspection. The postcode is 10018.", "status": "new", "draft": ""},
    {"id": "REQ-1043", "name": "Fixture C", "text": "Could you repair my unit? I have not provided a postcode. Routine priority.", "status": "new", "draft": ""},
    {"id": "REQ-1044", "name": "Fixture D", "text": "Routine repair at postcode 90210, please.", "status": "new", "draft": ""},
]
CATALOG = [
    {"id": "SKU-201", "name": "  Home   Installation  ", "text": "Installation of a residential unit.", "status": "unreviewed", "draft": ""},
    {"id": "SKU-202", "name": "Annual   Inspection", "text": "An annual inspection of a residential unit.", "status": "unreviewed", "draft": ""},
    {"id": "SKU-203", "name": "Repair Visit", "text": "", "status": "unreviewed", "draft": ""},
]


def ticket(key: bytes, payload: Any) -> str:
    return hmac.new(key, canonical(payload).encode(), hashlib.sha256).hexdigest()


class Site:
    def __init__(self, directory: Path, key: bytes):
        self.path = directory / "site.sqlite"
        self.key = key
        with self.connect() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS records(kind TEXT,id TEXT PRIMARY KEY,data TEXT);
              CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY,payload TEXT,result TEXT);
            """)
            for kind, records in (("requests", REQUESTS), ("catalog", CATALOG)):
                for record in records:
                    db.execute("INSERT OR IGNORE INTO records VALUES(?,?,?)",
                               (kind, record["id"], canonical({**record, "version": 1})))

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def records(self, kind: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT data FROM records WHERE kind=? ORDER BY id", (kind,))]

    def get(self, kind: str, rid: str) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT data FROM records WHERE kind=? AND id=?", (kind, rid)).fetchone()
        if not row:
            raise ValueError("Record not found")
        return json.loads(row[0])

    def receipt(self, op: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT result FROM receipts WHERE id=?", (op,)).fetchone()
        return json.loads(row[0]) if row else None

    def apply(self, payload: dict[str, Any], signature: str) -> dict[str, Any]:
        if not hmac.compare_digest(ticket(self.key, payload), signature):
            raise ValueError("Invalid write authorization")
        kind, rid = payload["kind"], payload["record_id"]
        changes = payload["changes"]
        allowed = {"status", "draft"} if kind == "requests" else {"name", "status", "draft"}
        if not changes or not set(changes) <= allowed or not all(isinstance(v, str) and len(v) <= 2000 for v in changes.values()):
            raise ValueError("Unregistered write fields")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT payload,result FROM receipts WHERE id=?", (payload["operation_id"],)).fetchone()
            if existing:
                if existing["payload"] != canonical(payload):
                    raise ValueError("Operation ID payload conflict")
                return json.loads(existing["result"])
            row = db.execute("SELECT data FROM records WHERE kind=? AND id=?", (kind, rid)).fetchone()
            if not row:
                raise ValueError("Record not found")
            record = json.loads(row[0])
            if record["version"] != payload["expected_version"]:
                raise ValueError("Stale record; prepare and approve a new proposal")
            record.update(changes)
            record["version"] += 1
            receipt = {"operation_id": payload["operation_id"], "payload_hash": digest(payload),
                       "record_id": rid, "version": record["version"], "changes": changes}
            db.execute("UPDATE records SET data=? WHERE id=?", (canonical(record), rid))
            db.execute("INSERT INTO receipts VALUES(?,?,?)", (payload["operation_id"], canonical(payload), canonical(receipt)))
        return receipt
