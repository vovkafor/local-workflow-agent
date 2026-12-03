"""Separate SQLite databases for application state and agent state."""

import fcntl
import json
import os
import secrets
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .contracts import canonical


class Store:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "agent.sqlite"
        with self.connect() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, data TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, run_id TEXT,
                time REAL, kind TEXT, data TEXT);
              CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, run_id TEXT,
                payload TEXT NOT NULL, state TEXT NOT NULL, receipt TEXT);
            """)
        key_path = self.directory / "site.key"
        if not key_path.exists():
            with tempfile.NamedTemporaryFile(mode="w", dir=self.directory, delete=False) as fd:
                temporary = Path(fd.name)
                fd.write(secrets.token_hex(32))
                fd.flush()
                os.fsync(fd.fileno())
            try:
                os.link(temporary, key_path)  # Publish a complete key atomically, never overwrite.
            except FileExistsError:
                pass
            finally:
                temporary.unlink()
        self.key = key_path.read_text().encode()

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

    @contextmanager
    def worker(self) -> Iterator[None]:
        # Serialize operator decisions and workers across processes, not just threads.
        with (self.directory / "worker.lock").open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Another worker is active; retry after it finishes") from exc
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def save(self, run: dict[str, Any]) -> None:
        run["updated_at"] = time.time()
        with self.connect() as db:
            db.execute("INSERT INTO runs VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                       (run["id"], canonical(run)))

    def get(self, rid: str) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT data FROM runs WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("Run not found")
        return json.loads(row[0])

    def list_runs(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute("SELECT data FROM runs ORDER BY rowid DESC LIMIT 50")]

    def event(self, rid: str, kind: str, data: Any) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO events(run_id,time,kind,data) VALUES(?,?,?,?)",
                       (rid, time.time(), kind, canonical(data)))

    def events(self, rid: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [{**dict(row), "data": json.loads(row["data"])} for row in db.execute(
                "SELECT * FROM events WHERE run_id=? ORDER BY seq", (rid,))]

    def operation(self, op: str, rid: str, payload: Any) -> dict[str, Any]:
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO operations VALUES(?,?,?,'pending',NULL)",
                       (op, rid, canonical(payload)))
            row = db.execute("SELECT * FROM operations WHERE id=?", (op,)).fetchone()
            assert row is not None
            if row["payload"] != canonical(payload):
                raise ValueError("Operation ID payload conflict")
            return dict(row)

    def commit_operation(self, op: str, receipt: Any) -> None:
        with self.connect() as db:
            db.execute("UPDATE operations SET state='committed',receipt=? WHERE id=?",
                       (canonical(receipt), op))
