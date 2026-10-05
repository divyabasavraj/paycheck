"""The worker's own trips, from their phone's GPS: how far they really rode and how long they waited.

Platforms pay per km and per minute of waiting, and the payout screen shows only their numbers.
The shift logger (the /shift web app) records the worker's own: during a shift they tap through
each order (accepted → at the restaurant → picked up → delivered) while the phone logs where
they are. This module turns those taps and points into, per order, the same three numbers an
`Order` has: pickup km, drop km and waiting minutes. Day 13's Auditor compares them with what
the platform paid for.

All of it is plain arithmetic in code, like the Auditor: no model, same answer every time.
Phone GPS is noisy, so the numbers are made to err low. A claim built on them should never ask
for more than the worker rode:
- fixes the phone itself rates as worse than 50 m are dropped;
- a fix that would mean riding faster than 120 km/h is a jump, and dropped;
- moves under 15 m are jitter (standing still, GPS wanders), and don't add distance;
- a hole in the track (phone asleep, no signal) is bridged with a straight line, which is
  shorter than any real road, and the leg is marked incomplete so nobody leans on it alone;
- waiting minutes are rounded down.
"""

import math
from datetime import datetime
from decimal import ROUND_DOWN, Decimal
from typing import Literal

from pydantic import BaseModel, Field

from paycheck.schemas import IST, Platform

MAX_ACCURACY_M = 50  # the phone's own error estimate; worse fixes are dropped
MAX_SPEED_KMH = 120  # faster than any delivery bike: a GPS jump
MIN_STEP_M = 15  # smaller moves are jitter
GAP_S = 60  # no fix for this long while the position changes = a hole in the track
GAP_M = 200
ANCHOR_S = 120  # a fix this soon before a leg starts is where the leg starts from

EventKind = Literal["shift_start", "shift_end", "accepted", "at_pickup", "picked_up", "delivered", "cancelled"]
STAGES = ("accepted", "at_pickup", "picked_up", "delivered")  # one order, in the order the worker taps them


class Point(BaseModel):
    t: int = Field(ge=0)  # ms since the epoch, from the phone
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    accuracy: float | None = Field(default=None, ge=0)  # metres, the phone's own estimate


class Event(BaseModel):
    id: str = Field(min_length=1, max_length=64)  # made by the phone, so a resend is recognised
    kind: EventKind
    t: int = Field(ge=0)
    trip_id: str = Field(default="", max_length=64)  # empty for shift_start / shift_end
    platform: Platform | None = None  # set on 'accepted'
    order_ref: str | None = Field(default=None, max_length=64)  # the order id, if the worker typed it


class Leg(BaseModel):
    """One stretch of riding: to the restaurant, or to the customer."""

    km: Decimal | None  # None: too few fixes to say anything
    points: int
    complete: bool  # tracked from start to end with no holes; only then is km close to the real ride


class Trip(BaseModel):
    trip_id: str
    platform: Platform | None
    order_ref: str | None
    status: Literal["open", "delivered", "cancelled"]
    accepted_at: datetime | None
    delivered_at: datetime | None
    pickup: Leg | None  # accepted → at the restaurant
    drop: Leg | None  # picked up → delivered
    wait_minutes: int | None  # at the restaurant → picked up
    restaurant: Point | None = None  # the fix nearest the 'at the restaurant' tap: which area the order came from


class Shift(BaseModel):
    started_at: datetime
    ended_at: datetime | None  # None while still on shift
    trips: list[Trip]


def metres(a: Point, b: Point) -> float:
    """Great-circle distance (haversine). Good to well under 1% at city scale."""
    r = 6_371_000
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def clean(points: list[Point]) -> list[Point]:
    """Time order, no inaccurate fixes, no jumps."""
    kept: list[Point] = []
    for p in sorted(points, key=lambda p: p.t):
        if p.accuracy is not None and p.accuracy > MAX_ACCURACY_M:
            continue
        if kept:
            hours = (p.t - kept[-1].t) / 3_600_000
            if hours <= 0 or metres(kept[-1], p) / 1000 / hours > MAX_SPEED_KMH:
                continue
        kept.append(p)
    return kept


def path(points: list[Point]) -> tuple[float, bool]:
    """Metres along cleaned points, and whether the track has a hole in it."""
    total, hole, last = 0.0, False, None
    for p in points:
        if last is None:
            last = p
            continue
        step = metres(last, p)
        if step < MIN_STEP_M:
            continue  # jitter; keep measuring from the last real position
        if p.t - last.t > GAP_S * 1000 and step > GAP_M:
            hole = True
        total += step
        last = p
    return total, hole


def leg(points: list[Point], start: int, end: int) -> Leg:
    """The ride between two taps. Starts from the last fix just before the tap, if there is one:
    a rider who taps 'accepted' and moves off before the next fix still has that first stretch counted."""
    inside = [p for p in points if start <= p.t <= end]
    before = [p for p in points if start - ANCHOR_S * 1000 <= p.t < start]
    track = before[-1:] + inside
    if len(track) < 2:
        return Leg(km=None, points=len(inside), complete=False)
    m, hole = path(track)
    covered = track[0].t - start <= GAP_S * 1000 and end - track[-1].t <= GAP_S * 1000
    km = (Decimal(m) / 1000).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return Leg(km=km, points=len(inside), complete=covered and not hole)


def _nearest(points: list[Point], t: int) -> Point | None:
    """The fix closest in time to a tap, if one is within ANCHOR_S of it."""
    near = [p for p in points if abs(p.t - t) <= ANCHOR_S * 1000]
    return min(near, key=lambda p: abs(p.t - t)) if near else None


def _ist(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, IST)


def trips(events: list[Event], points: list[Point]) -> list[Trip]:
    """Every order the worker tapped through, oldest first. A stage tapped twice keeps the last tap."""
    points = clean(points)
    by_trip: dict[str, dict[str, Event]] = {}
    for e in sorted(events, key=lambda e: e.t):
        if e.trip_id and e.kind in (*STAGES, "cancelled"):
            by_trip.setdefault(e.trip_id, {})[e.kind] = e
    found = []
    for trip_id, taps in by_trip.items():
        accepted, at_pickup, picked_up, delivered = (taps.get(s) for s in STAGES)
        first = accepted or next(iter(taps.values()))
        found.append(Trip(
            trip_id=trip_id,
            platform=first.platform,
            order_ref=first.order_ref,
            status="delivered" if delivered else "cancelled" if "cancelled" in taps else "open",
            accepted_at=_ist(accepted.t) if accepted else None,
            delivered_at=_ist(delivered.t) if delivered else None,
            pickup=leg(points, accepted.t, at_pickup.t) if accepted and at_pickup else None,
            drop=leg(points, picked_up.t, delivered.t) if picked_up and delivered else None,
            wait_minutes=(picked_up.t - at_pickup.t) // 60_000 if at_pickup and picked_up else None,
            restaurant=_nearest(points, at_pickup.t) if at_pickup else None,
        ))
    return sorted(found, key=lambda t: min(e.t for e in by_trip[t.trip_id].values()))


def shifts(events: list[Event], points: list[Point]) -> list[Shift]:
    """Shifts with their trips, oldest first. A trip belongs to the shift it was accepted in."""
    starts = sorted((e for e in events if e.kind in ("shift_start", "shift_end")), key=lambda e: e.t)
    spans: list[tuple[int, int | None]] = []
    for e in starts:
        if e.kind == "shift_start":
            if spans and spans[-1][1] is None:  # started again without ending: close the last one there
                spans[-1] = (spans[-1][0], e.t)
            spans.append((e.t, None))
        elif spans and spans[-1][1] is None:
            spans[-1] = (spans[-1][0], e.t)
    all_trips = trips(events, points)
    first_tap = {t.trip_id: min(e.t for e in events if e.trip_id == t.trip_id) for t in all_trips}
    return [Shift(started_at=_ist(s), ended_at=_ist(e) if e is not None else None,
                  trips=[t for t in all_trips if s <= first_tap[t.trip_id] <= (e if e is not None else math.inf)])
            for s, e in spans]
