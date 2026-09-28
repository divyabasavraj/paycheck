"""Per-worker memory in SQLite: what the Orchestrator needs to remember between messages.

A chat arrives one message at a time, so anything that spans messages lives here, not in
the process: the screenshot read waiting for the worker's YES, their language, every audit
they confirmed, and findings queued for the agent that acts on them (Advocate, Collective).

SQLite because it's one file, needs no server, and survives a restart. Stored objects are
the same Pydantic models the agents use, saved as JSON, so nothing is re-parsed by hand.
"""

import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from paycheck.auditor import AuditReport, Finding
from paycheck.evidence import EvidenceResult

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "paycheck.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS workers (
    worker_id TEXT PRIMARY KEY,
    language TEXT NOT NULL DEFAULT 'English',
    pending TEXT  -- EvidenceResult JSON waiting for the worker's confirmation
);
CREATE TABLE IF NOT EXISTS audits (
    id INTEGER PRIMARY KEY,
    worker_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    subject TEXT NOT NULL,
    total_owed TEXT NOT NULL,  -- Decimal as text: SQLite REAL would turn ₹0.10 into 0.1000000001
    report TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (worker_id, platform, subject)  -- the same payout sent twice is one audit
);
CREATE TABLE IF NOT EXISTS queue (
    id INTEGER PRIMARY KEY,
    audit_id INTEGER NOT NULL REFERENCES audits(id),
    worker_id TEXT NOT NULL,
    route TEXT NOT NULL,  -- 'advocate' or 'collective'
    finding TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new'
);
"""

Route = Literal["advocate", "collective"]


class SavedAudit(BaseModel):
    id: int
    platform: str
    subject: str
    total_owed: Decimal
    report: AuditReport
    created_at: datetime


class QueuedFinding(BaseModel):
    id: int
    audit_id: int
    worker_id: str
    finding: Finding
    status: str


class Memory:
    def __init__(self, path: str | Path = DEFAULT_DB):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def _worker(self, worker_id: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO workers (worker_id) VALUES (?)", (worker_id,))

    # --- Language ---

    def language(self, worker_id: str) -> str:
        row = self.db.execute("SELECT language FROM workers WHERE worker_id = ?", (worker_id,)).fetchone()
        return row[0] if row else "English"

    def set_language(self, worker_id: str, language: str) -> None:
        with self.db:
            self._worker(worker_id)
            self.db.execute("UPDATE workers SET language = ? WHERE worker_id = ?", (language, worker_id))

    # --- The read waiting for YES ---

    def pending(self, worker_id: str) -> EvidenceResult | None:
        row = self.db.execute("SELECT pending FROM workers WHERE worker_id = ?", (worker_id,)).fetchone()
        return EvidenceResult.model_validate_json(row[0]) if row and row[0] else None

    def set_pending(self, worker_id: str, result: EvidenceResult | None) -> None:
        with self.db:
            self._worker(worker_id)
            self.db.execute("UPDATE workers SET pending = ? WHERE worker_id = ?",
                            (result.model_dump_json() if result else None, worker_id))

    # --- Audits and the findings they queue ---

    def save_audit(self, worker_id: str, report: AuditReport) -> SavedAudit | None:
        """Store the audit and queue each finding for its agent. None if this payout was already audited."""
        now = datetime.now(UTC).isoformat()
        with self.db:
            self._worker(worker_id)
            cursor = self.db.execute(
                "INSERT OR IGNORE INTO audits (worker_id, platform, subject, total_owed, report, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (worker_id, report.platform.value, report.subject, str(report.total_owed),
                 report.model_dump_json(), now))
            if cursor.rowcount == 0:
                return None
            self.db.executemany(
                "INSERT INTO queue (audit_id, worker_id, route, finding) VALUES (?, ?, ?, ?)",
                [(cursor.lastrowid, worker_id, f.route, f.model_dump_json()) for f in report.findings])
        return self.audits(worker_id)[-1]

    def audits(self, worker_id: str) -> list[SavedAudit]:
        rows = self.db.execute(
            "SELECT id, platform, subject, total_owed, report, created_at FROM audits "
            "WHERE worker_id = ? ORDER BY id", (worker_id,))
        return [SavedAudit(id=i, platform=p, subject=s, total_owed=Decimal(t),
                           report=AuditReport.model_validate_json(r), created_at=c)
                for i, p, s, t, r, c in rows]

    def queued(self, route: Route, status: str = "new") -> list[QueuedFinding]:
        rows = self.db.execute(
            "SELECT id, audit_id, worker_id, finding, status FROM queue WHERE route = ? AND status = ? ORDER BY id",
            (route, status))
        return [QueuedFinding(id=i, audit_id=a, worker_id=w, finding=Finding.model_validate_json(f), status=s)
                for i, a, w, f, s in rows]
