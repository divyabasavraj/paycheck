"""Coach: what the worker really makes per hour after fuel, by time of day and by area, and how
many days count toward gig-worker social security.

Plain arithmetic, like the Auditor. It needs two things the worker already gives PayCheck:
- trips from the shift logger (gps.py): when each order started and ended, how far they rode,
  and where they picked it up;
- each order's pay, from the order screens they confirmed. A trip with no screen has no known
  pay, so it is left out and counted, never guessed.

Time is the honest part. The hour a rider spends waiting for the next order is part of what that
order cost them, so each order counts the time from the previous delivery (or the start of the
shift) to its own delivery, and fuel for every km ridden in that time, including riding back.
Idle time after the last order of a shift belongs to no order and is left out.

Social security (Code on Social Security, 2020 and the Central Rules, 2026): a gig worker
qualifies with 90 days with one app, or 120 across apps, in a financial year. A day counts if
they earned anything from that app that day, and two apps on one day are two days. The rules
live in data/social_security.json with their sources.
"""

import json
from datetime import date, datetime
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from pydantic import BaseModel, computed_field

from paycheck import gps
from paycheck.auditor import match_trip
from paycheck.evidence import rupees
from paycheck.gps import Event, Point, Trip
from paycheck.i18n import day, tr
from paycheck.schemas import Order, Platform

DATA = Path(__file__).resolve().parents[2] / "data"
# (name, from hour, to hour) by the time the order was accepted. Late night wraps past midnight.
SLOTS = (("morning (6–11)", 6, 11), ("lunch (11–3)", 11, 15), ("afternoon (3–7)", 15, 19),
         ("dinner (7–11)", 19, 23), ("late night (11–6)", 23, 30))
MIN_ORDERS = 3  # fewer orders than this in a slot say nothing about it yet


class Zone(BaseModel):
    name: str
    lat: float
    lon: float


class Bucket(BaseModel):
    """Orders added up: their pay, the time they took and the fuel they burned."""

    name: str
    orders: int = 0
    seconds: int = 0
    km: Decimal = Decimal("0")
    pay: Decimal = Decimal("0")
    fuel: Decimal = Decimal("0")

    @computed_field
    @property
    def net(self) -> Decimal:
        return self.pay - self.fuel

    @computed_field
    @property
    def per_hour(self) -> Decimal | None:
        if not self.seconds:
            return None
        return (self.net * 3600 / self.seconds).quantize(Decimal("1"), rounding=ROUND_DOWN)

    def add(self, seconds: int, km: Decimal, pay: Decimal, fuel: Decimal) -> None:
        self.orders += 1
        self.seconds += seconds
        self.km += km
        self.pay += pay
        self.fuel += fuel


class CoachReport(BaseModel):
    fuel_per_km: Decimal
    total: Bucket
    by_slot: list[Bucket]  # in the order of the day
    by_zone: list[Bucket]  # best ₹/hour first
    unpaid: int  # delivered trips with no order screen: pay unknown, left out

    @property
    def best_slot(self) -> Bucket | None:
        """The best time of day, once at least two have enough orders to compare."""
        enough = [b for b in self.by_slot if b.orders >= MIN_ORDERS]
        return max(enough, key=lambda b: b.per_hour) if len(enough) >= 2 else None


class Days(BaseModel):
    since: date
    by_platform: dict[Platform, int]
    one_app: int  # days needed with one app
    all_apps: int  # days needed across apps

    @computed_field
    @property
    def total(self) -> int:
        return sum(self.by_platform.values())

    @computed_field
    @property
    def qualifies(self) -> bool:
        return any(n >= self.one_app for n in self.by_platform.values()) or self.total >= self.all_apps


def load_zones(city: str = "bengaluru") -> tuple[list[Zone], float]:
    data = json.loads((DATA / "zones" / f"{city}.json").read_text())
    return [Zone(**z) for z in data["zones"]], data["radius_m"]


def load_rules() -> dict:
    return json.loads((DATA / "social_security.json").read_text())


def zone_of(p: Point | None, zones: list[Zone], radius_m: float) -> str:
    if p is None:
        return "elsewhere"
    dist, name = min((gps.metres(p, Point(t=0, lat=z.lat, lon=z.lon)), z.name) for z in zones)
    return name if dist <= radius_m else "elsewhere"


def slot_of(at: datetime) -> str:
    hour = at.hour if at.hour >= 6 else at.hour + 24
    return next(name for name, start, end in SLOTS if start <= hour < end)


class Span(BaseModel):
    """One delivered order's share of a shift: the time and km it cost, where and when it came from."""

    trip: Trip
    order: Order | None  # None: no pay screenshot for this trip
    seconds: int
    km: Decimal
    zone: str
    slot: str


def spans(events: list[Event], points: list[Point], orders: list[Order],
          zones: list[Zone] | None = None, radius_m: float = 3000) -> list[Span]:
    """Every delivered trip, with the time from the previous delivery (or the shift start) to its own."""
    if zones is None:
        zones, radius_m = load_zones()
    track = gps.clean(points)
    all_trips = gps.trips(events, points)
    paid: dict[str, Order] = {}
    for o in orders:
        if t := match_trip(o, all_trips):
            paid[t.trip_id] = o

    found = []
    for shift in gps.shifts(events, points):
        free_from = shift.started_at
        delivered = sorted((t for t in shift.trips if t.status == "delivered" and t.delivered_at),
                           key=lambda t: t.delivered_at)
        for t in delivered:
            start = min(free_from, t.accepted_at or free_from)  # batched orders overlap: start no later than accepted
            free_from = max(free_from, t.delivered_at)
            seconds, km = _span(track, start, t.delivered_at)
            found.append(Span(trip=t, order=paid.get(t.trip_id), seconds=seconds, km=km,
                              zone=zone_of(t.restaurant, zones, radius_m), slot=slot_of(t.accepted_at or t.delivered_at)))
    return found


def coach(events: list[Event], points: list[Point], orders: list[Order], fuel_per_km: Decimal,
          zones: list[Zone] | None = None, radius_m: float = 3000) -> CoachReport:
    total = Bucket(name="total")
    slots = {name: Bucket(name=name) for name, _, _ in SLOTS}
    areas: dict[str, Bucket] = {}
    unpaid = 0
    for s in spans(events, points, orders, zones, radius_m):
        if s.order is None:
            unpaid += 1
            continue
        fuel = (s.km * fuel_per_km).quantize(Decimal("0.01"))
        for bucket in (total, slots[s.slot], areas.setdefault(s.zone, Bucket(name=s.zone))):
            bucket.add(s.seconds, s.km, s.order.total_pay, fuel)

    return CoachReport(fuel_per_km=fuel_per_km, total=total, unpaid=unpaid,
                       by_slot=[b for b in slots.values() if b.orders],
                       by_zone=sorted(areas.values(), key=lambda b: b.per_hour or 0, reverse=True))


def _span(track: list[Point], start: datetime, end: datetime) -> tuple[int, Decimal]:
    """Seconds between two moments, and km ridden in them (erring low, as gps.py does)."""
    lo, hi = start.timestamp() * 1000, end.timestamp() * 1000
    m, _ = gps.path([p for p in track if lo <= p.t <= hi])
    return int(hi - lo) // 1000, (Decimal(m) / 1000).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def year_start(today: date, rules: dict | None = None) -> date:
    """The first day of the financial year `today` is in (1 April in India)."""
    month, day_ = (int(x) for x in (rules or load_rules())["year_starts"].split("-"))
    start = date(today.year, month, day_)
    return start if today >= start else date(today.year - 1, month, day_)


def engagement_days(orders: list[Order], trips: list[Trip], today: date, rules: dict | None = None) -> Days:
    """Days with any earnings, per app, this financial year. Each app counts its own days."""
    rules = rules or load_rules()
    since = year_start(today, rules)
    worked = {(o.platform, o.completed_at.date()) for o in orders}
    worked |= {(t.platform, t.delivered_at.date()) for t in trips
               if t.status == "delivered" and t.platform and t.delivered_at}
    by_platform: dict[Platform, int] = {}
    for platform, d in worked:
        if since <= d <= today:
            by_platform[platform] = by_platform.get(platform, 0) + 1
    return Days(since=since, by_platform=dict(sorted(by_platform.items(), key=lambda kv: -kv[1])),
                one_app=rules["one_app_days"], all_apps=rules["all_apps_days"])


# --- What the worker reads -------------------------------------------------------------------

def coach_text(report: CoachReport, days: int, language: str = "English") -> str:
    def t(english: str, **values) -> str:
        return tr(language, english, **values)

    if not report.total.orders:
        lines = [t("I need your trips and your pay to work this out. Send TRIPS for the shift logger, "
                   "and send a screenshot of each order's pay.")]
        if report.unpaid:
            lines.append(t("{n} logged orders had no screenshot of their pay, so they aren't counted yet.",
                           n=report.unpaid))
        return "\n\n".join(lines)

    lines = [t("What you made in the last {days} days, after fuel at about {fuel} a km. Each order counts the "
               "time from your previous delivery (or the start of your shift) to this one. Bonuses aren't included.",
               days=days, fuel=rupees(report.fuel_per_km)), "",
             t("Overall: {rate} an hour from {orders} orders ({pay} pay, {fuel} fuel).",
               rate=_rate(report.total), orders=report.total.orders,
               pay=rupees(report.total.pay), fuel=rupees(report.total.fuel)), "",
             t("By time of day:")]
    lines += [_row(b, t(b.name), language) for b in report.by_slot]
    lines += ["", t("By the area you picked up from:")]
    lines += [_row(b, t(b.name) if b.name == "elsewhere" else b.name, language) for b in report.by_zone]
    if best := report.best_slot:
        lines += ["", t("Your best time so far: {slot}.", slot=t(best.name))]
    if report.unpaid:
        lines += ["", t("{n} logged orders had no screenshot of their pay, so they aren't counted yet.",
                        n=report.unpaid)]
    return "\n".join(lines)


def _row(b: Bucket, name: str, language: str) -> str:
    return "• " + tr(language, "{name}: {rate} an hour ({orders} orders)",
                     name=name, rate=_rate(b), orders=b.orders)


def _rate(b: Bucket) -> str:
    """₹/hour with its sign: fuel can cost more than a slow hour pays."""
    rate = b.per_hour or Decimal("0")
    return ("-" if rate < 0 else "") + rupees(rate)


def days_text(d: Days, language: str = "English", rules: dict | None = None) -> str:
    def t(english: str, **values) -> str:
        return tr(language, english, **values)

    eshram = (rules or load_rules())["eshram"]
    nudge = t("Register on e-Shram if you haven't yet: it's free, and these benefits reach you through it. "
              "Go to {url} or call {phone} (Monday to Saturday, 8am to 8pm, in Hindi, Bengali, Kannada and more). "
              "You need your Aadhaar.", url=eshram["url"].removeprefix("https://"), phone=eshram["helpline"])
    if not d.by_platform:
        return "\n\n".join([t("I haven't seen any days of work since {day}. Send TRIPS to log your shifts, "
                              "or send your order screenshots.", day=day(d.since, language, year=True)), nudge])
    lines = [t("Days you earned on each app since {day} (gig-worker social security counts these):",
               day=day(d.since, language, year=True))]
    lines += ["• " + t("{platform}: {n} of {need} days", platform=p.value.title(), n=n, need=d.one_app)
              for p, n in d.by_platform.items()]
    if len(d.by_platform) > 1:
        lines.append("• " + t("All apps together: {n} of {need} days", n=d.total, need=d.all_apps))
    if d.qualifies:
        lines += ["", t("That's enough days for the gig-worker social security schemes this year.")]
    lines += ["", t("I only count days you logged trips or sent order screenshots for, so your app's own count "
                    "may be higher."), "", nudge]
    return "\n".join(lines)
