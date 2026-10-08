"""Per-worker memory in SQLite: what the Orchestrator needs to remember between messages.

A chat arrives one message at a time, so anything that spans messages lives here, not in
the process: the screenshot read waiting for the worker's YES, their language, every audit
they confirmed, findings queued for the agent that acts on them (Advocate, Collective), and
the appeals they approved, with the date each was filed so its deadlines can be tracked, the
rate cards they sent from their own app (Day 10), the trips their phone logged (Day 12), and
every order screen they confirmed (Day 14: the Coach needs each order's pay), and the
anonymised pool Collective Insights reads (Day 17).

SQLite because it's one file, needs no server, and survives a restart. Stored objects are
the same Pydantic models the agents use, saved as JSON, so nothing is re-parsed by hand.
"""

import functools
import hashlib
import secrets
import sqlite3
import threading
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from paycheck.advocate import Appeal
from paycheck.auditor import AuditReport, Finding, RateCard
from paycheck.collective import Contribution
from paycheck.evidence import EvidenceResult
from paycheck.gps import Event, Point
from paycheck.schemas import Order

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
CREATE TABLE IF NOT EXISTS orders (
    worker_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    order_id TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    order_json TEXT NOT NULL,  -- Order JSON, as confirmed
    PRIMARY KEY (worker_id, platform, order_id)
);
CREATE TABLE IF NOT EXISTS shift_links (
    worker_id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,  -- sha256 of the link's secret: a leaked database opens no one's trips
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS page_links (
    worker_id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,  -- the worker's own dashboard page (Day 18); same rules as shift links
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shift_consent (
    worker_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,  -- which consent text they agreed to
    agreed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gps_points (
    worker_id TEXT NOT NULL,
    t INTEGER NOT NULL,  -- ms since the epoch
    lat REAL NOT NULL,  -- floats are fine here: nothing is paid in degrees
    lon REAL NOT NULL,
    accuracy REAL,
    PRIMARY KEY (worker_id, t)  -- a batch the phone sends again is stored once
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pool (
    id INTEGER PRIMARY KEY,
    rider TEXT NOT NULL,  -- salted hash of the worker id, only to count distinct riders
    contribution TEXT NOT NULL  -- Contribution JSON: area, day, slot, pay, time, findings; no ids or places
);
CREATE TABLE IF NOT EXISTS gps_events (
    worker_id TEXT NOT NULL,
    id TEXT NOT NULL,
    event TEXT NOT NULL,  -- Event JSON
    t INTEGER NOT NULL,
    PRIMARY KEY (worker_id, id)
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
    """Every public method holds the instance's lock (see the loop after the class), so one
    Memory can be shared by threads: one connection, one statement sequence at a time. Workers'
    messages run side by side (channel.py); each method is short, so they wait milliseconds."""

    def __init__(self, path: str | Path = DEFAULT_DB):
        self._lock = threading.RLock()  # re-entrant: methods call each other (pseudonym, _worker)
        # Other connections (the shift logger's, the dashboard's) write to the same file: wait for
        # them instead of failing with "database is locked", and use WAL so readers don't block writers.
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=15)
        self.db.execute("PRAGMA journal_mode = WAL")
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

    # --- Orders the worker confirmed, for the Coach ---

    def save_orders(self, worker_id: str, orders: list[Order]) -> None:
        with self.db:
            self._worker(worker_id)
            self.db.executemany("INSERT OR REPLACE INTO orders (worker_id, platform, order_id, completed_at, order_json) "
                                "VALUES (?, ?, ?, ?, ?)",
                                [(worker_id, o.platform.value, o.order_id, o.completed_at.isoformat(), o.model_dump_json())
                                 for o in orders])

    def orders(self, worker_id: str, since: datetime | None = None) -> list[Order]:
        rows = self.db.execute("SELECT order_json FROM orders WHERE worker_id = ? ORDER BY completed_at", (worker_id,))
        found = [Order.model_validate_json(o) for (o,) in rows]
        return [o for o in found if since is None or o.completed_at >= since]

    # --- The Collective's pool: no worker ids, only a salted hash to count riders ---

    def pseudonym(self, worker_id: str) -> str:
        """The same worker always gets the same hash; without this database's salt it can't be
        recomputed from a phone number (there are few enough numbers to try them all)."""
        row = self.db.execute("SELECT value FROM meta WHERE key = 'pool_salt'").fetchone()
        if row is None:
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('pool_salt', ?)", (secrets.token_hex(16),))
            row = self.db.execute("SELECT value FROM meta WHERE key = 'pool_salt'").fetchone()
        return hashlib.sha256(f"{row[0]}:{worker_id}".encode()).hexdigest()[:16]

    def add_to_pool(self, contributions: list[Contribution]) -> None:
        with self.db:
            self.db.executemany("INSERT INTO pool (rider, contribution) VALUES (?, ?)",
                                [(c.rider, c.model_dump_json()) for c in contributions])

    def pool(self) -> list[Contribution]:
        return [Contribution.model_validate_json(c) for (c,) in self.db.execute("SELECT contribution FROM pool ORDER BY id")]

    def pool_version(self) -> int:
        """Changes whenever the pool does, so a report built from it can be cached."""
        row = self.db.execute("SELECT COALESCE(MAX(id), 0) * 1000003 + COUNT(*) FROM pool").fetchone()
        return row[0]

    def leave_pool(self, worker_id: str) -> int:
        """Take a worker's contributions back out. Returns how many there were."""
        with self.db:
            return self.db.execute("DELETE FROM pool WHERE rider = ?", (self.pseudonym(worker_id),)).rowcount

    # --- The shift logger: a private link, consent, and the trips the phone logged ---

    def new_shift_link(self, worker_id: str) -> str:
        """A fresh secret for the worker's shift-logger link. Any older link stops working."""
        return self._new_link("shift_links", worker_id)

    def shift_worker(self, token: str) -> str | None:
        return self._link_worker("shift_links", token)

    def new_page_link(self, worker_id: str) -> str:
        """A fresh secret for the worker's dashboard page. Separate from the shift link, so
        sending one never turns the other off."""
        return self._new_link("page_links", worker_id)

    def page_worker(self, token: str) -> str | None:
        return self._link_worker("page_links", token)

    def _new_link(self, table: str, worker_id: str) -> str:
        token = secrets.token_urlsafe(24)
        with self.db:
            self._worker(worker_id)
            self.db.execute(f"INSERT OR REPLACE INTO {table} (worker_id, token_hash, created_at) VALUES (?, ?, ?)",
                            (worker_id, _hash(token), datetime.now(UTC).isoformat()))
        return token

    def _link_worker(self, table: str, token: str) -> str | None:
        row = self.db.execute(f"SELECT worker_id FROM {table} WHERE token_hash = ?", (_hash(token),)).fetchone()
        return row[0] if row else None

    def consent(self, worker_id: str) -> int | None:
        """The consent version the worker agreed to, or None."""
        row = self.db.execute("SELECT version FROM shift_consent WHERE worker_id = ?", (worker_id,)).fetchone()
        return row[0] if row else None

    def set_consent(self, worker_id: str, version: int) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO shift_consent (worker_id, version, agreed_at) VALUES (?, ?, ?)",
                            (worker_id, version, datetime.now(UTC).isoformat()))

    def save_track(self, worker_id: str, points: list[Point], events: list[Event]) -> None:
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO gps_points (worker_id, t, lat, lon, accuracy) VALUES (?, ?, ?, ?, ?)",
                                [(worker_id, p.t, p.lat, p.lon, p.accuracy) for p in points])
            self.db.executemany("INSERT OR IGNORE INTO gps_events (worker_id, id, event, t) VALUES (?, ?, ?, ?)",
                                [(worker_id, e.id, e.model_dump_json(), e.t) for e in events])

    def track(self, worker_id: str, since: int = 0) -> tuple[list[Event], list[Point]]:
        """Taps and GPS fixes from `since` (ms since the epoch) on."""
        events = [Event.model_validate_json(e) for (e,) in self.db.execute(
            "SELECT event FROM gps_events WHERE worker_id = ? AND t >= ? ORDER BY t", (worker_id, since))]
        points = [Point(t=t, lat=lat, lon=lon, accuracy=acc) for t, lat, lon, acc in self.db.execute(
            "SELECT t, lat, lon, accuracy FROM gps_points WHERE worker_id = ? AND t >= ? ORDER BY t",
            (worker_id, since))]
        return events, points

    def delete_track(self, worker_id: str) -> None:
        """Withdrawing consent deletes every location and tap. The link stays, so they can start again."""
        with self.db:
            for table in ("gps_points", "gps_events", "shift_consent"):
                self.db.execute(f"DELETE FROM {table} WHERE worker_id = ?", (worker_id,))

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


def _locked(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


for _name, _method in list(vars(Memory).items()):
    if callable(_method) and not _name.startswith("__"):
        setattr(Memory, _name, _locked(_method))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
