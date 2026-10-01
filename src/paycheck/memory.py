"""Per-worker memory in SQLite: what the Orchestrator needs to remember between messages.

A chat arrives one message at a time, so anything that spans messages lives here, not in
the process: the screenshot read waiting for the worker's YES, their language, every audit
they confirmed, findings queued for the agent that acts on them (Advocate, Collective), and
the appeals they approved, with the date each was filed so its deadlines can be tracked, and
the rate cards they sent from their own app (Day 10).

SQLite because it's one file, needs no server, and survives a restart. Stored objects are
the same Pydantic models the agents use, saved as JSON, so nothing is re-parsed by hand.
"""

import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from paycheck.advocate import Appeal
from paycheck.auditor import AuditReport, Finding, RateCard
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
CREATE TABLE IF NOT EXISTS appeals (
    id INTEGER PRIMARY KEY,
    worker_id TEXT NOT NULL,
    audit_id INTEGER NOT NULL REFERENCES audits(id),
    step TEXT NOT NULL,  -- in_app, idrc, board
    status TEXT NOT NULL,  -- draft (waiting for SEND), filed, discarded
    appeal TEXT NOT NULL,
    filed_on TEXT  -- starts the deadline clocks
);
CREATE TABLE IF NOT EXISTS rate_cards (
    worker_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    effective_from TEXT NOT NULL,
    card TEXT NOT NULL,  -- RateCard JSON, source included
    PRIMARY KEY (worker_id, platform, effective_from)  -- the same card sent again replaces itself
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


class SavedAppeal(BaseModel):
    id: int
    audit_id: int
    step: str
    status: str
    appeal: Appeal
    filed_on: date | None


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

    def set_queue_status(self, audit_id: int, route: Route, status: str) -> None:
        with self.db:
            self.db.execute("UPDATE queue SET status = ? WHERE audit_id = ? AND route = ?", (status, audit_id, route))

    # --- Rate cards from the worker's own app ---

    def save_rate_card(self, worker_id: str, card: RateCard) -> None:
        with self.db:
            self._worker(worker_id)
            self.db.execute("INSERT OR REPLACE INTO rate_cards (worker_id, platform, effective_from, card) "
                            "VALUES (?, ?, ?, ?)",
                            (worker_id, card.platform.value, card.effective_from.isoformat(), card.model_dump_json()))

    def rate_cards(self, worker_id: str) -> list[RateCard]:
        rows = self.db.execute("SELECT card FROM rate_cards WHERE worker_id = ? ORDER BY effective_from", (worker_id,))
        return [RateCard.model_validate_json(card) for (card,) in rows]

    # --- Appeals: a draft waits for SEND; filed ones have deadlines ---

    def save_draft(self, worker_id: str, audit_id: int, appeal: Appeal) -> SavedAppeal:
        """Keep one draft per worker: a new one replaces any draft not yet approved."""
        with self.db:
            self.db.execute("UPDATE appeals SET status = 'discarded' WHERE worker_id = ? AND status = 'draft'",
                            (worker_id,))
            self.db.execute("INSERT INTO appeals (worker_id, audit_id, step, status, appeal) VALUES (?, ?, ?, 'draft', ?)",
                            (worker_id, audit_id, appeal.step, appeal.model_dump_json()))
        return self.draft(worker_id)

    def draft(self, worker_id: str) -> SavedAppeal | None:
        found = self._appeals("worker_id = ? AND status = 'draft'", (worker_id,))
        return found[-1] if found else None

    def discard_draft(self, worker_id: str) -> bool:
        with self.db:
            cursor = self.db.execute("UPDATE appeals SET status = 'discarded' WHERE worker_id = ? AND status = 'draft'",
                                     (worker_id,))
        return cursor.rowcount > 0

    def file_appeal(self, appeal_id: int, on: date) -> None:
        with self.db:
            self.db.execute("UPDATE appeals SET status = 'filed', filed_on = ? WHERE id = ?", (on.isoformat(), appeal_id))

    def appeals(self, worker_id: str, audit_id: int | None = None) -> list[SavedAppeal]:
        """Filed appeals, oldest first."""
        if audit_id is None:
            return self._appeals("worker_id = ? AND status = 'filed'", (worker_id,))
        return self._appeals("worker_id = ? AND status = 'filed' AND audit_id = ?", (worker_id, audit_id))

    def _appeals(self, where: str, args: tuple) -> list[SavedAppeal]:
        rows = self.db.execute(f"SELECT id, audit_id, step, status, appeal, filed_on FROM appeals WHERE {where} ORDER BY id", args)
        return [SavedAppeal(id=i, audit_id=a, step=st, status=s, appeal=Appeal.model_validate_json(j), filed_on=f)
                for i, a, st, s, j, f in rows]
