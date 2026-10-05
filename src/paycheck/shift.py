"""The shift logger's server side: the /shift web app and the small API it talks to.

The worker gets a private link from the bot (send TRIPS). The secret is in the link's
#fragment, which browsers never send to a server or put in a Referer, so it doesn't end up in
logs; the page keeps it and sends it as a Bearer token. Only the token's hash is stored.

Nothing is recorded before the worker agrees to the consent screen, and the server checks
that too: a phone that skips the screen gets 403. Withdrawing deletes every point and tap.

The phone queues points and taps while offline and sends them in batches. Points are keyed by
their time and taps by an id the phone made, so a batch sent twice is stored once.
"""

import threading
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from paycheck import gps
from paycheck.gps import Event, Point, Shift
from paycheck.i18n import CODES
from paycheck.memory import Memory
from paycheck.schemas import IST

CONSENT_VERSION = 1  # bump when the consent text changes: everyone is asked again
WEB = Path(__file__).resolve().parent / "web" / "shift"

router = APIRouter(prefix="/api/shift")
app = StaticFiles(directory=WEB, html=True)

# Its own connection, so a GPS upload never waits behind a 30-second screenshot read.
# SQLite takes care of two connections to one file; the lock keeps this one to one thread at a time.
_lock = threading.Lock()


@cache
def get_store() -> Memory:
    return Memory()


def worker(authorization: str = Header(default=""), store: Memory = Depends(get_store)) -> str:
    token = authorization.removeprefix("Bearer ").strip()
    with _lock:
        found = store.shift_worker(token) if token else None
    if found is None:
        raise HTTPException(401, "This link isn't valid any more. Send TRIPS to PayCheck for a new one.")
    return found


class Me(BaseModel):
    language: str  # the code the page picks its words by: en, hi, bn, kn
    consented: bool
    consent_version: int


class Consent(BaseModel):
    version: int


class Batch(BaseModel):
    points: list[Point] = Field(default_factory=list, max_length=5000)
    events: list[Event] = Field(default_factory=list, max_length=500)


@router.get("/me")
def me(worker_id: str = Depends(worker), store: Memory = Depends(get_store)) -> Me:
    with _lock:
        language, agreed = store.language(worker_id), store.consent(worker_id)
    return Me(language=CODES.get(language, "en"), consented=agreed == CONSENT_VERSION,
              consent_version=CONSENT_VERSION)


@router.post("/consent")
def consent(body: Consent, worker_id: str = Depends(worker), store: Memory = Depends(get_store)) -> dict:
    if body.version != CONSENT_VERSION:
        raise HTTPException(409, "The consent text has changed. Reload the page.")
    with _lock:
        store.set_consent(worker_id, body.version)
    return {"status": "ok"}


@router.delete("/data")
def delete(worker_id: str = Depends(worker), store: Memory = Depends(get_store)) -> dict:
    with _lock:
        store.delete_track(worker_id)
    return {"status": "deleted"}


@router.post("/sync")
def sync(batch: Batch, worker_id: str = Depends(worker), store: Memory = Depends(get_store)) -> dict:
    with _lock:
        if store.consent(worker_id) != CONSENT_VERSION:
            raise HTTPException(403, "No consent: nothing was saved.")
        store.save_track(worker_id, batch.points, batch.events)
    return {"points": len(batch.points), "events": len(batch.events)}


@router.get("/shifts")
def shifts(days: int = 1, worker_id: str = Depends(worker), store: Memory = Depends(get_store)) -> list[Shift]:
    """Shifts started today (Indian time) and the `days - 1` days before, newest first."""
    midnight = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    since = int((midnight - timedelta(days=max(days, 1) - 1)).timestamp() * 1000)
    with _lock:
        events, points = store.track(worker_id, since)
    return gps.shifts(events, points)[::-1]
