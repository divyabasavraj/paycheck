"""Collective Insights: what many workers' audits show that no single audit can.

One rider can appeal a missing ₹40, but nobody can appeal a rate card. And one rider whose km
were undercounted twice can't tell bad luck from a platform's map that is wrong for a whole
area. Pooled, the same audits can: "Blinkit riders in Koramangala make 18% less an hour since
the 1 Sep rate card", or "Zomato pays for fewer km than riders ride on 40% of Whitefield orders,
since 3 Aug". That is evidence a union, the Welfare Board or a journalist can use.

Plain arithmetic again, no model. Input is the pool: one `Contribution` per confirmed audit,
already stripped down to what aggregation needs (memory.py adds them, Day 16's simulator makes
200 riders' worth). Privacy, by design:
- no names, numbers or order ids: a rider is a salted hash, only used to count distinct riders;
- no coordinates or clock times: the area name, the day and the time-of-day slot;
- nothing is reported about a group of fewer than K_MIN riders (k-anonymity). A pattern seen in
  only three riders could point at who they are, and is too thin to be evidence anyway.

Two kinds of insight:
1. Rate changes (rule_change findings): net ₹/hour after fuel in the weeks before and after a
   new rate card, per area, counting only riders who worked both before and after. Same riders
   on both sides, so a change in who works there can't fake (or hide) the effect.
2. Patterns in underpayment (rule_violation findings): a kind of finding that comes up far more
   often in one area than in the rest of the platform, and the week it started.
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field, computed_field

from paycheck.auditor import AuditReport, FindingCategory, FindingKind, RateCard, worse_terms
from paycheck.coach import Span, slot_of
from paycheck.evidence import _day, rupees
from paycheck.schemas import Order, PayoutStatement, Platform

K_MIN = 5  # fewer distinct riders than this and a group is never shown
WINDOW = timedelta(days=28)  # how far before and after a rate change to compare
MIN_RIDER_ORDERS = 5  # a rider counts on a side of a rate change only with this many orders there
MIN_RATE = Decimal("0.05")  # a finding on fewer than 5% of checks is noise, not a pattern
CONCENTRATION = 2  # an area's rate must be at least twice the rest of the platform's
ONSET_JUMP = 3  # the rate after a start week must be at least 3× the rate before it
GPS_KINDS = {FindingKind.KM_UNDERCOUNTED, FindingKind.WAIT_UNDERCOUNTED}  # only checkable on GPS-logged orders


class Flag(BaseModel):
    kind: FindingKind
    category: FindingCategory
    amount: Decimal | None = None


class Contribution(BaseModel):
    """One confirmed audit, as much as the pool needs and no more."""

    rider: str  # salted hash of the worker id
    platform: Platform
    day: date
    zone: str | None = None  # pickup area, from the shift logger
    slot: str | None = None  # time of day (coach.SLOTS)
    orders: int = 1  # a weekly payout screen covers many
    pay: Decimal = Decimal("0")
    seconds: int | None = None  # time the order took, from the previous delivery; GPS-logged orders only
    km: Decimal | None = None
    flags: list[Flag] = Field(default_factory=list)

    @property
    def gps(self) -> bool:
        return self.seconds is not None


def contribution(rider: str, report: AuditReport, order: Order | None = None,
                 statement: PayoutStatement | None = None, span: Span | None = None) -> Contribution:
    """The pool's copy of an audit. `span` is the order's share of a logged shift, if any."""
    flags = [Flag(kind=f.kind, category=f.category, amount=f.amount) for f in report.findings]
    if order is not None:
        return Contribution(rider=rider, platform=order.platform, day=order.completed_at.date(),
                            zone=span.zone if span and span.zone != "elsewhere" else None,
                            slot=span.slot if span else slot_of(order.completed_at),
                            pay=order.total_pay, seconds=span.seconds if span else None,
                            km=span.km if span else None, flags=flags)
    if statement is not None:
        return Contribution(rider=rider, platform=statement.platform, day=statement.period_end,
                            orders=statement.order_count or len(statement.orders),
                            pay=statement.order_earnings or Decimal("0"), flags=flags)
    raise ValueError("A contribution needs the order or the statement that was audited.")


class RateImpact(BaseModel):
    platform: Platform
    zone: str | None  # None: all areas together
    since: date
    changes: list[str]  # what got worse on the new card
    riders: int  # riders who worked both before and after
    orders_before: int
    orders_after: int
    per_hour_before: Decimal
    per_hour_after: Decimal
    lost: Decimal  # rate_cut amounts on these riders' orders after the change

    @computed_field
    @property
    def change_pct(self) -> Decimal:
        return _pct((self.per_hour_after - self.per_hour_before) / self.per_hour_before)


class Pattern(BaseModel):
    platform: Platform
    kind: FindingKind
    zone: str | None  # None: across the whole platform, not one area
    checks: int  # audits where this could have been found
    hits: int
    riders: int  # distinct riders it happened to
    owed: Decimal
    rate_elsewhere: Decimal | None  # same platform, other areas
    since: date | None  # the week it started; None if it was there from the start

    @computed_field
    @property
    def rate(self) -> Decimal:
        return Decimal(self.hits) / self.checks


class CollectiveReport(BaseModel):
    riders: int
    checks: int
    first_day: date | None
    last_day: date | None
    impacts: list[RateImpact]
    patterns: list[Pattern]  # most riders first
    hidden: int  # groups left out because they had fewer than K_MIN riders


def insights(pool: list[Contribution], cards: list[RateCard], fuel_per_km: Decimal) -> CollectiveReport:
    hidden: list[int] = [0]
    days = [c.day for c in pool]
    return CollectiveReport(riders=len({c.rider for c in pool}), checks=len(pool),
                            first_day=min(days, default=None), last_day=max(days, default=None),
                            impacts=rate_impacts(pool, cards, fuel_per_km, hidden),
                            patterns=patterns(pool, hidden), hidden=hidden[0])


# --- 1. Rate changes -------------------------------------------------------------------------

def rate_impacts(pool: list[Contribution], cards: list[RateCard], fuel_per_km: Decimal,
                 hidden: list[int] | None = None) -> list[RateImpact]:
    hidden = hidden if hidden is not None else [0]
    found = []
    for card, previous in _card_changes(cards):
        changes = [what for _, what in worse_terms(card, previous)]
        if not changes:
            continue
        since = card.effective_from
        timed = [c for c in pool if c.platform == card.platform and c.gps and since - WINDOW <= c.day < since + WINDOW]
        zones = sorted({c.zone for c in timed if c.zone})
        for zone in [None, *zones]:
            group = [c for c in timed if zone is None or c.zone == zone]
            before = [c for c in group if c.day < since]
            after = [c for c in group if c.day >= since]
            both = _regulars(before) & _regulars(after)
            if len(both) < K_MIN:
                hidden[0] += bool(group)
                continue
            before = [c for c in before if c.rider in both]
            after = [c for c in after if c.rider in both]
            lost = sum((f.amount or Decimal("0") for c in after for f in c.flags if f.kind == FindingKind.RATE_CUT),
                       Decimal("0"))
            found.append(RateImpact(platform=card.platform, zone=zone, since=since, changes=changes, riders=len(both),
                                    orders_before=len(before), orders_after=len(after),
                                    per_hour_before=_per_hour(before, fuel_per_km),
                                    per_hour_after=_per_hour(after, fuel_per_km), lost=lost))
    # Per card: all areas first, then the hardest-hit area first.
    return sorted(found, key=lambda i: (i.platform, i.since, i.zone is not None, i.change_pct))


def _card_changes(cards: list[RateCard]) -> list[tuple[RateCard, RateCard]]:
    by_platform: dict[Platform, list[RateCard]] = {}
    for c in sorted(cards, key=lambda c: c.effective_from):
        by_platform.setdefault(c.platform, []).append(c)
    return [(history[i], history[i - 1]) for history in by_platform.values() for i in range(1, len(history))]


def _regulars(group: list[Contribution]) -> set[str]:
    counts: dict[str, int] = {}
    for c in group:
        counts[c.rider] = counts.get(c.rider, 0) + 1
    return {r for r, n in counts.items() if n >= MIN_RIDER_ORDERS}


def _per_hour(group: list[Contribution], fuel_per_km: Decimal) -> Decimal:
    """Net ₹/hour after fuel, pooled: all their pay over all their time (not an average of averages)."""
    net = sum((c.pay - (c.km or Decimal("0")) * fuel_per_km for c in group), Decimal("0"))
    seconds = sum(c.seconds for c in group)
    return (net * 3600 / seconds).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


# --- 2. Patterns in underpayment ---------------------------------------------------------------

def patterns(pool: list[Contribution], hidden: list[int] | None = None) -> list[Pattern]:
    hidden = hidden if hidden is not None else [0]
    found = []
    kinds = sorted({(c.platform, f.kind) for c in pool for f in c.flags
                    if f.category == FindingCategory.RULE_VIOLATION})
    for platform, kind in kinds:
        checked = [c for c in pool if c.platform == platform and (c.gps or kind not in GPS_KINDS)]
        in_zones, withheld = [], False
        for zone in sorted({c.zone for c in checked if c.zone}):
            here = [c for c in checked if c.zone == zone]
            rest = [c for c in checked if c.zone != zone]
            p = _pattern(platform, kind, zone, here, rest)
            if p is None:
                continue
            if p.riders < K_MIN:
                withheld = True
                continue
            if p.rate >= MIN_RATE and (not p.rate_elsewhere or p.rate >= CONCENTRATION * p.rate_elsewhere):
                in_zones.append(p)
        if not in_zones:
            # Not in one area more than others: report it platform-wide if it's common enough.
            p = _pattern(platform, kind, None, checked, [])
            if p is not None and p.riders >= K_MIN and p.rate >= MIN_RATE:
                in_zones.append(p)
            withheld = withheld or (p is not None and p.riders < K_MIN)
        found += in_zones
        hidden[0] += withheld  # one per platform and kind of finding, however many areas
    return sorted(found, key=lambda p: (-p.riders, -p.rate))


def _hit(c: Contribution, kind: FindingKind) -> bool:
    return any(f.kind == kind for f in c.flags)


def _pattern(platform: Platform, kind: FindingKind, zone: str | None,
             here: list[Contribution], rest: list[Contribution]) -> Pattern | None:
    hits = [c for c in here if _hit(c, kind)]
    if not hits:
        return None
    rest_hits = sum(_hit(c, kind) for c in rest)
    owed = sum((f.amount or Decimal("0") for c in hits for f in c.flags if f.kind == kind), Decimal("0"))
    return Pattern(platform=platform, kind=kind, zone=zone, checks=len(here), hits=len(hits),
                   riders=len({c.rider for c in hits}), owed=owed,
                   rate_elsewhere=Decimal(rest_hits) / len(rest) if rest else None,
                   since=onset(here, kind))


def onset(group: list[Contribution], kind: FindingKind) -> date | None:
    """The Monday of the week a finding started, if it clearly started partway through.

    Tries every split into "before" and "after" (at least two weeks each) and keeps the one where
    the rate jumps the most, if the rate after is at least ONSET_JUMP times the rate before."""
    weeks: dict[date, list[int]] = {}
    for c in group:
        monday = c.day - timedelta(days=c.day.weekday())
        weeks.setdefault(monday, [0, 0])
        weeks[monday][0] += 1
        weeks[monday][1] += _hit(c, kind)
    order = sorted(weeks)
    best, best_jump = None, Decimal("0")
    for i in range(2, len(order) - 1):
        before = _rate(weeks, order[:i])
        after = _rate(weeks, order[i:])
        if after >= MIN_RATE and after >= ONSET_JUMP * before and after - before > best_jump:
            best, best_jump = order[i], after - before
    return best


def _rate(weeks: dict[date, list[int]], keys: list[date]) -> Decimal:
    checks = sum(weeks[k][0] for k in keys)
    return Decimal(sum(weeks[k][1] for k in keys)) / checks if checks else Decimal("0")


def _pct(x: Decimal) -> Decimal:
    return (x * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


# --- Areas, for the map -----------------------------------------------------------------------

class AreaStat(BaseModel):
    """One area on the map, over the pool's last WINDOW. Withheld areas show no numbers."""

    name: str
    lat: float
    lon: float
    riders: int | None  # None: fewer than K_MIN, withheld
    orders: int | None
    per_hour: Decimal | None  # net after fuel
    patterns: int  # underpayment patterns found in this area (whole period)


def areas(pool: list[Contribution], zones: list, patterns_found: list[Pattern], fuel_per_km: Decimal) -> list[AreaStat]:
    """Riders, orders and net ₹/hour per area in the last WINDOW of the pool (GPS-logged orders only)."""
    last = max((c.day for c in pool), default=None)
    recent = [c for c in pool if c.gps and c.zone and last and c.day > last - WINDOW]
    found = []
    for z in zones:
        here = [c for c in recent if c.zone == z.name]
        riders = len({c.rider for c in here})
        shown = riders >= K_MIN
        found.append(AreaStat(name=z.name, lat=z.lat, lon=z.lon, riders=riders if shown else None,
                              orders=len(here) if shown else None,
                              per_hour=_per_hour(here, fuel_per_km) if shown else None,
                              patterns=sum(p.zone == z.name for p in patterns_found)))
    return found


# --- The evidence brief -------------------------------------------------------------------------

# What each finding means, written for someone who has never seen a payout screen.
KIND_TEXT = {
    FindingKind.KM_UNDERCOUNTED: "paid for fewer km than riders' phones logged",
    FindingKind.WAIT_UNDERCOUNTED: "counted less waiting time than riders' phones logged",
    FindingKind.WAIT_UNPAID: "didn't pay for waiting time the screen itself shows",
    FindingKind.DISTANCE_UNDERPAID: "paid less for distance than the rate card says",
    FindingKind.BELOW_MINIMUM_PAY: "paid less than the minimum per order",
    FindingKind.NET_SHORTFALL: "paid less than the payout's own line items add up to",
    FindingKind.INCENTIVE_UNPAID: "didn't pay a bonus whose target was met",
    FindingKind.UNEXPLAINED_DEDUCTION: "deducted money without giving a reason",
}


def brief(report: CollectiveReport) -> str:
    """Plain-English evidence for a union, the Welfare Board or the press. Every number is computed."""
    if not report.checks:
        return "No audits in the pool yet."
    lines = [f"PayCheck collective evidence: {report.riders} riders, {report.checks} audited screens, "
             f"{_day(report.first_day, year=True)} to {_day(report.last_day, year=True)}.",
             f"Groups of fewer than {K_MIN} riders are never shown ({report.hidden} left out).", ""]
    lines.append("Rate changes")
    if not report.impacts:
        lines.append("• Not enough riders worked both before and after a rate change to measure it.")
    for i in report.impacts:
        where = i.zone or "all areas"
        direction = "fell" if i.change_pct < 0 else "rose"
        lines.append(f"• {i.platform.value.title()}, {where}: net pay per hour after fuel {direction} "
                     f"{abs(i.change_pct)}% after the {_day(i.since, year=True)} rate card "
                     f"({rupees(i.per_hour_before)} → {rupees(i.per_hour_after)} an hour; {i.riders} riders who "
                     f"worked the {WINDOW.days} days before and after, {i.orders_before} + {i.orders_after} orders). "
                     f"{'; '.join(i.changes)}." + (f" Lost to the cut on these orders: {rupees(i.lost)}." if i.lost else ""))
    lines += ["", "Underpayment patterns"]
    if not report.patterns:
        lines.append("• None above the noise.")
    for p in report.patterns:
        where = f"in {p.zone}" if p.zone else "across all areas"
        what = KIND_TEXT.get(p.kind, p.kind.value.replace("_", " "))
        screens = "GPS-logged orders" if p.kind in GPS_KINDS else "audited screens"
        line = (f"• {p.platform.value.title()} {what} on {_pct(p.rate)}% of {screens} {where} "
                f"({p.hits} of {p.checks}; {p.riders} riders; {rupees(p.owed)} unpaid)")
        if p.zone and p.rate_elsewhere is not None:
            line += f", against {_pct(p.rate_elsewhere)}% in other areas"
        line += f". Since the week of {_day(p.since, year=True)}." if p.since else "."
        lines.append(line)
    return "\n".join(lines)
