"""The dashboard's API (Days 18–19). The Next.js app in dashboard/ is only a view of these.

Three audiences, three kinds of access:
- **A worker** sees their own page: every check, what they're owed, their complaints and the
  dates that matter. They get a private link from the bot (send PAGE), with the secret in the
  #fragment, exactly like the shift logger's link. Only its hash is stored.
- **Anyone** can see the collective view: it is built from the anonymised pool and never
  shows a group of fewer than 5 riders, so there is nothing private in it.
- **The operator** (a union organiser, or whoever runs the demo) sees the live "agents
  thinking" view and can send demo messages. That needs DASHBOARD_TOKEN; without it both are off.
  The live view shows message text, so it isn't public even though it carries no ids.
"""

import asyncio
import json
import secrets
import threading
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from paycheck.auditor import Finding, load_rate_cards
from paycheck.coach import load_zones
from paycheck.collective import AreaStat, CollectiveReport, areas, brief, insights
from paycheck.config import settings
from paycheck.evidence import EvidenceResult, ScreenType, rate_card_result
from paycheck.i18n import CODES, NATIVE, tr
from paycheck.memory import DEFAULT_DB, Memory
from paycheck.orchestrator import Message, Orchestrator, Reply
from paycheck.schemas import Order, PayoutStatement, RateCardScreen
from paycheck.trace import Step, tracer

MOCKS = Path(__file__).resolve().parents[2] / "data" / "mock_screens"

router = APIRouter(prefix="/api")
# Its own connection, like the shift logger's; one thread at a time on it.
_lock = threading.Lock()


@cache
def get_store() -> Memory:
    return Memory()


@cache
def get_bot() -> Orchestrator:
    return Orchestrator(get_store())


# --- The worker's own page -----------------------------------------------------------------------

class ClockView(BaseModel):
    label: str  # in the worker's language
    due: date
    days_left: int
    approximate: bool


class ComplaintView(BaseModel):
    step: str  # in_app, idrc, board
    ladder: list[tuple[str, str]]  # every step: (id, name in the worker's language)
    filed_on: date | None
    clocks: list[ClockView]
    text: str  # the complaint itself, in English: it goes to the platform


class AuditView(BaseModel):
    id: int
    platform: str
    subject: str
    issued_on: date | None
    owed: Decimal
    lost: Decimal
    findings: list[Finding]  # `detail` and `rule` stay English; the page translates the kind
    notes: list[str]
    complaint: ComplaintView | None


class WorkerPage(BaseModel):
    language: str  # en, hi, bn, kn
    language_name: str
    owed: Decimal
    lost: Decimal
    audits: list[AuditView]  # newest first
    draft_waiting: bool  # a complaint draft waits for SEND in the chat


def page_worker(authorization: str = Header(default="")) -> str:
    token = authorization.removeprefix("Bearer ").strip()
    with _lock:
        found = get_store().page_worker(token) if token else None
    if found is None:
        raise HTTPException(401, "This link isn't valid any more. Send PAGE to PayCheck for a new one.")
    return found


@router.get("/me")
def me(worker_id: str = Depends(page_worker)) -> WorkerPage:
    bot, store = get_bot(), get_store()
    with _lock:
        language = store.language(worker_id)
        audits = store.audits(worker_id)
        latest = {a.audit_id: a for a in bot.latest_by_audit(worker_id)}
        today = bot.today()
        views = []
        for a in reversed(audits):
            complaint = None
            if saved := latest.get(a.id):
                clocks = bot.clock_items(worker_id, a.id, saved.step, today)
                complaint = ComplaintView(
                    step=saved.step, filed_on=saved.filed_on, text=saved.appeal.text,
                    ladder=[(s.id, tr(language, s.name)) for s in bot.ladder.steps],
                    clocks=[ClockView(label=tr(language, c.label), due=c.due, days_left=c.days_left,
                                      approximate=c.approximate) for c in clocks])
            views.append(AuditView(id=a.id, platform=a.platform, subject=a.report.subject,
                                   issued_on=a.report.issued_on, owed=a.total_owed,
                                   lost=a.report.lost_to_rule_changes, findings=a.report.findings,
                                   notes=a.report.notes, complaint=complaint))
        draft = store.draft(worker_id) is not None
    return WorkerPage(language=CODES.get(language, "en"), language_name=NATIVE.get(language, language),
                      owed=sum((v.owed for v in views), Decimal("0")), lost=sum((v.lost for v in views), Decimal("0")),
                      audits=views, draft_waiting=draft)


# --- The collective view (public: anonymised, k ≥ 5) ---------------------------------------------

class CollectiveView(BaseModel):
    report: CollectiveReport
    areas: list[AreaStat]
    brief: str
    simulated: bool  # built from the simulated city, not real riders


_collective: dict = {}


@router.get("/collective")
def collective() -> CollectiveView:
    """Built once per change to the pool: the simulated city's 171k records take a few seconds."""
    path = settings.collective_db or str(DEFAULT_DB)
    store = Memory(path)
    key = (path, store.pool_version())
    if _collective.get("key") != key:
        pool = store.pool()
        report = insights(pool, load_rate_cards(), settings.fuel_cost_per_km)
        zones, _ = load_zones()
        _collective.update(key=key, view=CollectiveView(
            report=report, areas=areas(pool, zones, report.patterns, settings.fuel_cost_per_km),
            brief=brief(report), simulated="simulated" in Path(path).name))
    return _collective["view"]


# --- The operator: live agent steps and demo messages ---------------------------------------------

def operator(authorization: str = Header(default="")) -> None:
    if not settings.dashboard_token:
        raise HTTPException(503, "Set DASHBOARD_TOKEN in .env to turn on the live view.")
    if not secrets.compare_digest(authorization.removeprefix("Bearer ").strip(), settings.dashboard_token):
        raise HTTPException(401, "Wrong operator token.")


@router.get("/live", dependencies=[Depends(operator)])
def live(after: int = 0) -> list[Step]:
    """Steps newer than `after`. The stream below is the same, pushed."""
    return tracer.since(after)


@router.get("/live/stream", dependencies=[Depends(operator)])
async def live_stream(request: Request, after: int = 0) -> StreamingResponse:
    return StreamingResponse(_stream(request, after), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def _stream(request: Request, after: int, poll: float = 0.25, ping_every: int = 60):
    """Server-sent events: one `data:` line per step. A comment every ~15 s keeps proxies from
    closing a quiet connection."""
    idle = 0
    while not await request.is_disconnected():
        steps = tracer.since(after)
        for s in steps:
            after = s.id
            yield f"id: {s.id}\ndata: {s.model_dump_json()}\n\n"
        idle = 0 if steps else idle + 1
        if idle >= ping_every:
            idle = 0
            yield ": ping\n\n"
        await asyncio.sleep(poll)


class Screen(BaseModel):
    name: str
    kind: str
    planted_issue: str


class DemoMessage(BaseModel):
    worker: str = "rider"  # becomes demo-<worker>: demo messages never touch a real worker
    text: str | None = None
    screen: str | None = None  # a mock screen's name: its ground truth stands in for the vision model


@router.get("/demo/screens", dependencies=[Depends(operator)])
def screens() -> list[Screen]:
    return [Screen(**s) for s in json.loads((MOCKS / "manifest.json").read_text()) if (MOCKS / f"{s['name']}.json").exists()]


@router.post("/demo/message", dependencies=[Depends(operator)])
def demo_message(body: DemoMessage) -> Reply:
    worker = f"demo-{body.worker}"[:64]
    if body.screen:
        if body.screen not in {s.name for s in screens()}:
            raise HTTPException(404, "No mock screen with that name.")
        result = mock_result(body.screen, get_bot().today())
        bot = Orchestrator(get_store(), read_screen=lambda image, mime: result)
        message = Message(worker_id=worker, image=b"mock")
    elif body.text:
        bot, message = get_bot(), Message(worker_id=worker, text=body.text[:500])
    else:
        raise HTTPException(422, "Send text or a screen.")
    with _lock:
        return bot.handle(message)


def mock_result(name: str, today: date) -> EvidenceResult:
    """A mock screen's ground truth, as the Evidence agent would return it after a perfect read."""
    data = json.loads((MOCKS / f"{name}.json").read_text())
    if "order_id" in data:
        return EvidenceResult(screen_type=ScreenType.ORDER, order=Order(**data))
    if "effective_from" in data:
        return rate_card_result(RateCardScreen(**data), today)
    return EvidenceResult(screen_type=ScreenType.PAYOUT_STATEMENT, statement=PayoutStatement(**data))
