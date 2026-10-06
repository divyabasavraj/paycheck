"""Auditor: expected pay vs actual pay, in plain Python. No LLM touches these numbers.

Input is what the worker confirmed from the Evidence agent. Output is a list of findings,
each one of two kinds:

- rule_violation: paid less than the platform's own rules say. Goes to the Advocate (appeal).
- rule_change: paid correctly, but the rules got worse. Goes to Collective Insights, because
  one worker can't appeal a rate card, but many workers' numbers can show its effect.

Rules come from rate cards: the illustrative ones in data/rate_cards.json, replaced per platform
by any rate card screen the worker sent from their own app and confirmed (Day 10). A rule a card doesn't state is skipped,
never guessed. Checks that need no rate card (bonus paid, deductions explained, totals add up)
run for every platform.

Day 13: an order screen can also be checked against the worker's own record of that order from
the shift logger (gps.py). The screen says how many km and minutes the platform counted; the
phone says how many the worker rode and waited. Only GPS legs tracked end to end count as
evidence, and the GPS numbers already err low.
"""

import json
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from paycheck.evidence import EvidenceResult, _day, rupees
from paycheck.gps import Trip
from paycheck.schemas import Order, PayoutStatement, Platform, RateCard

RATE_CARDS = Path(__file__).resolve().parents[2] / "data" / "rate_cards.json"
# Platforms round per order, so a gap smaller than this is noise, not underpayment.
TOLERANCE = Decimal("1.00")
# A rate change is news for this long; after that it's just the rate.
RULE_CHANGE_WINDOW = timedelta(days=90)
# Platforms pay for a map route; the rider's own route can be a little longer for good reasons
# (one-way streets, a blocked road). Only a gap beyond both of these is the platform's undercount.
GPS_KM_MARGIN = Decimal("0.10")  # 10% of the km the screen counts
GPS_MIN_EXTRA_KM = Decimal("0.5")
GPS_WAIT_MARGIN = 2  # minutes: the taps are by hand
# An order screen without the worker's order number matches a logged trip only if exactly one
# trip on that platform was delivered this close to the screen's time.
MATCH_WINDOW = timedelta(minutes=5)


class FindingCategory(StrEnum):
    RULE_VIOLATION = "rule_violation"
    RULE_CHANGE = "rule_change"


class FindingKind(StrEnum):
    NET_SHORTFALL = "net_shortfall"  # line items add up to more than was paid
    INCENTIVE_UNPAID = "incentive_unpaid"  # target met, bonus not (fully) paid
    UNEXPLAINED_DEDUCTION = "unexplained_deduction"
    BELOW_MINIMUM_PAY = "below_minimum_pay"
    WAIT_UNPAID = "wait_unpaid"
    DISTANCE_UNDERPAID = "distance_underpaid"
    KM_UNDERCOUNTED = "km_undercounted"  # the phone logged more km than the platform paid for
    WAIT_UNDERCOUNTED = "wait_undercounted"  # the phone logged a longer wait than the platform paid for
    RATE_CUT = "rate_cut"  # the only rule_change kind so far


class Finding(BaseModel):
    kind: FindingKind
    category: FindingCategory
    amount: Decimal | None  # owed (violation) or lost (change); None when it can't be computed
    detail: str  # the facts with numbers; the Day 5 explainer turns this into the worker's language
    rule: str  # which rule, and from which rate card

    @computed_field
    @property
    def route(self) -> Literal["advocate", "collective"]:
        return "advocate" if self.category == FindingCategory.RULE_VIOLATION else "collective"


class AuditReport(BaseModel):
    platform: Platform
    subject: str  # "payout 14 Sep – 20 Sep 2026" or "order SWG-88214"
    issued_on: date | None = None  # when the platform told the worker (payout end / order day): starts complaint clocks
    findings: list[Finding] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)  # context that isn't a finding

    @computed_field
    @property
    def total_owed(self) -> Decimal:
        return sum((f.amount or Decimal("0") for f in self.findings
                    if f.category == FindingCategory.RULE_VIOLATION), Decimal("0"))

    @computed_field
    @property
    def lost_to_rule_changes(self) -> Decimal:
        return sum((f.amount or Decimal("0") for f in self.findings
                    if f.category == FindingCategory.RULE_CHANGE), Decimal("0"))


def load_rate_cards(path: Path = RATE_CARDS) -> list[RateCard]:
    return [RateCard(**card) for card in json.loads(path.read_text())["cards"]]


def with_worker_cards(cards: list[RateCard], own: list[RateCard]) -> list[RateCard]:
    """A worker's own confirmed cards replace the built-in ones for that platform.

    Not merged: a rate change is only measured between two cards of the same source, so an
    illustrative ₹25 next to the app's real ₹20 never shows up as a "rate cut"."""
    mine = {c.platform for c in own}
    return [c for c in cards if c.platform not in mine] + own


def audit(result: EvidenceResult, cards: list[RateCard] | None = None, trips: list[Trip] | None = None) -> AuditReport:
    """Audit a confirmed Evidence result. `trips` are the worker's logged trips, if any."""
    cards = load_rate_cards() if cards is None else cards
    if result.statement:
        return audit_statement(result.statement, cards)
    if result.order:
        return audit_order(result.order, cards, match_trip(result.order, trips or []))
    raise ValueError("Nothing to audit: the screenshot wasn't read.")


def match_trip(o: Order, trips: list[Trip]) -> Trip | None:
    """The logged trip that is this order: by order number if the worker typed it, else by time.

    A wrong match would claim money for another order's ride, so time alone must be unambiguous."""
    done = [t for t in trips if t.status == "delivered" and t.platform in (None, o.platform)]
    if same := [t for t in done if t.order_ref and _ref(t.order_ref) == _ref(o.order_id)]:
        return same[-1]
    near = [t for t in done if not t.order_ref and t.delivered_at is not None
            and abs(t.delivered_at - o.completed_at) <= MATCH_WINDOW]
    return near[0] if len(near) == 1 else None


def _ref(order_id: str) -> str:
    return order_id.strip().lstrip("#").strip().lower()


def audit_statement(s: PayoutStatement, cards: list[RateCard]) -> AuditReport:
    report = AuditReport(platform=s.platform, subject=f"payout {_day(s.period_start)} – {_day(s.period_end, year=True)}",
                         issued_on=s.period_end)
    violation = _adder(report, FindingCategory.RULE_VIOLATION)

    gap = s.computed_net - s.reported_net
    if gap > TOLERANCE:
        violation(FindingKind.NET_SHORTFALL, gap,
                  f"Earnings, bonuses and deductions add up to {rupees(s.computed_net)}, "
                  f"but {rupees(s.reported_net)} was paid.",
                  "The amount paid must match the statement's own line items.")
    elif gap < -TOLERANCE:
        report.notes.append(f"Paid {rupees(-gap)} more than the line items add up to. "
                            "Maybe a row wasn't read; not treated as a problem.")

    for i in s.incentives:
        if i.shortfall > TOLERANCE:
            violation(FindingKind.INCENTIVE_UNPAID, i.shortfall,
                      f"'{i.name}': {i.completed_orders}/{i.target_orders} orders done (target met), "
                      f"{rupees(i.promised_amount)} promised, {rupees(i.paid_amount)} paid.",
                      "A bonus whose target was met must be paid in full.")

    for d in s.deductions:
        if not d.reason and d.amount > 0:  # a "None  ₹0.00" row misread as a deduction takes nothing
            violation(FindingKind.UNEXPLAINED_DEDUCTION, d.amount,
                      f"{rupees(d.amount)} deducted as '{d.label or d.type.value}' with no reason given.",
                      "Every deduction must state its reason.")

    card, previous = _cards_for(cards, s.platform, s.period_start)
    if card is None:
        report.notes.append(f"No rate card for {s.platform.value.title()} yet, "
                            "so only the statement's own numbers were checked.")
        return report

    if card.min_per_order is not None and s.order_count and s.order_earnings is not None:
        # Weekly screens show totals, so only the average can be checked against a per-order minimum.
        expected = card.min_per_order * s.order_count
        if expected - s.order_earnings > TOLERANCE:
            violation(FindingKind.BELOW_MINIMUM_PAY, expected - s.order_earnings,
                      f"{s.order_count} orders earned {rupees(s.order_earnings)}, below "
                      f"{s.order_count} × {rupees(card.min_per_order)} = {rupees(expected)}.",
                      _cite(card, f"minimum {rupees(card.min_per_order)} per order"))

    _rate_changes(report, card, previous, s.period_start, orders=s.order_count)
    return report


def audit_order(o: Order, cards: list[RateCard], trip: Trip | None = None) -> AuditReport:
    report = AuditReport(platform=o.platform, subject=f"order {o.order_id}", issued_on=o.completed_at.date())
    violation = _adder(report, FindingCategory.RULE_VIOLATION)
    card, previous = _cards_for(cards, o.platform, o.completed_at.date())
    if card is None:
        report.notes.append(f"No rate card for {o.platform.value.title()} yet, so this order wasn't checked.")
        return report

    if card.min_per_order is not None and card.min_per_order - o.base_pay > TOLERANCE:
        violation(FindingKind.BELOW_MINIMUM_PAY, card.min_per_order - o.base_pay,
                  f"Base pay was {rupees(o.base_pay)}.",
                  _cite(card, f"minimum {rupees(card.min_per_order)} per order"))

    wait_due = None
    if card.free_wait_minutes is not None and card.wait_pay_per_minute is not None and o.wait_minutes is not None:
        paid_minutes = max(o.wait_minutes - card.free_wait_minutes, 0)
        wait_due = card.wait_pay_per_minute * paid_minutes
        if wait_due - o.wait_pay > TOLERANCE:
            violation(FindingKind.WAIT_UNPAID, wait_due - o.wait_pay,
                      f"Waited {o.wait_minutes} min: {paid_minutes} min beyond the free "
                      f"{card.free_wait_minutes} should earn {rupees(wait_due)}, but {rupees(o.wait_pay)} was paid.",
                      _cite(card, _wait_rule(card)))

    km = _paid_km(o, card)
    km_due = None
    if card.per_km is not None and km is not None:
        km_due, why, rule = _distance_due(card, km, o.drop_distance_km)
        if km_due - o.distance_pay > TOLERANCE:
            violation(FindingKind.DISTANCE_UNDERPAID, km_due - o.distance_pay,
                      f"Distance pay should be {why}, but {rupees(o.distance_pay)} was paid.",
                      _cite(card, rule))

    if trip is not None:
        _gps_checks(report, o, card, trip, km, km_due, wait_due)
    _rate_changes(report, card, previous, o.completed_at.date(), orders=1)
    return report


def _distance_due(card: RateCard, km: Decimal, drop_km: Decimal | None) -> tuple[Decimal, str, str]:
    """What `km` paid km should earn on this card, how it adds up, and the rule."""
    due = (card.per_km * km).quantize(Decimal("0.01"))
    why = f"{km} km × {rupees(card.per_km)} = {rupees(due)}"
    rule = f"{rupees(card.per_km)} per km ({card.paid_km.replace('_', ' ')})"
    if (card.long_distance_km is not None and card.long_distance_pay is not None
            and drop_km is not None and drop_km > card.long_distance_km):
        due += card.long_distance_pay
        why += f", plus {rupees(card.long_distance_pay)} return pay for a drop over {card.long_distance_km} km"
        rule += f"; {rupees(card.long_distance_pay)} return pay over {card.long_distance_km} km"
    return due, why, rule


def _wait_rule(card: RateCard) -> str:
    return f"{rupees(card.wait_pay_per_minute)}/min after {card.free_wait_minutes} min"


def _gps_checks(report: AuditReport, o: Order, card: RateCard, trip: Trip,
                screen_km: Decimal | None, km_due: Decimal | None, wait_due: Decimal | None) -> None:
    """The worker's own trip against what the screen counted.

    Each claim is only what the GPS adds on top of the screen's own numbers: if the screen
    already shows a shortfall, that finding asks for it and this one asks for the rest, never both."""
    violation = _adder(report, FindingCategory.RULE_VIOLATION)
    logged = "Your phone's log of this order"

    gps_km = _gps_paid_km(trip, card)
    if gps_km is None:
        if trip.drop is not None:
            report.notes.append("Your phone's GPS had gaps on this order, so its km weren't used as evidence.")
    elif card.per_km is not None:
        extra = gps_km - (screen_km or Decimal("0"))
        if screen_km is None or extra > max(GPS_MIN_EXTRA_KM, screen_km * GPS_KM_MARGIN):
            gps_drop = trip.drop.km if trip.drop else None
            due, why, rule = _distance_due(card, gps_km, gps_drop)
            owed = due - max(o.distance_pay, km_due or Decimal("0"))
            if owed > TOLERANCE:
                counted = f"the screen counts {screen_km} km" if screen_km is not None else "the screen shows no km"
                violation(FindingKind.KM_UNDERCOUNTED, owed,
                          f"{logged} shows at least {gps_km} km of riding, but {counted}. "
                          f"The km you rode should earn {why}; {rupees(owed)} of that wasn't paid.",
                          _cite(card, rule))
        else:
            report.notes.append(f"Your phone's km ({gps_km} km) agree with the screen's.")

    if trip.wait_minutes is not None and card.free_wait_minutes is not None and card.wait_pay_per_minute is not None:
        if o.wait_minutes is None or trip.wait_minutes - o.wait_minutes >= GPS_WAIT_MARGIN:
            paid_minutes = max(trip.wait_minutes - card.free_wait_minutes, 0)
            due = card.wait_pay_per_minute * paid_minutes
            owed = due - max(o.wait_pay, wait_due or Decimal("0"))
            if owed > TOLERANCE:
                counted = f"the screen counts {o.wait_minutes} min" if o.wait_minutes is not None else "the screen shows no wait"
                violation(FindingKind.WAIT_UNDERCOUNTED, owed,
                          f"{logged} shows you waited {trip.wait_minutes} min at the restaurant, but {counted}. "
                          f"{paid_minutes} min beyond the free {card.free_wait_minutes} min should earn "
                          f"{rupees(due)}; {rupees(owed)} of that wasn't paid.",
                          _cite(card, _wait_rule(card)))


def _gps_paid_km(trip: Trip, card: RateCard) -> Decimal | None:
    """The km the card pays for, from legs tracked end to end only."""
    legs = [trip.drop] if card.paid_km == "drop" else [trip.pickup, trip.drop]
    if any(leg is None or not leg.complete or leg.km is None for leg in legs):
        return None
    return sum((leg.km for leg in legs), Decimal("0"))


# Rate card fields a worker loses from: name, whether lower is worse, how to show a value.
_RATE_FIELDS = {
    "min_per_order": ("minimum pay per order", True, rupees),
    "per_km": ("pay per km", True, rupees),
    "wait_pay_per_minute": ("waiting pay per minute", True, rupees),
    "long_distance_pay": ("long-distance return pay", True, rupees),
    "free_wait_minutes": ("unpaid waiting time", False, lambda v: f"{v} min"),
    "long_distance_km": ("distance before return pay", False, lambda v: f"{v} km"),
}


def worse_terms(card: RateCard, previous: RateCard) -> list[tuple[str, str]]:
    """Each term that got worse for the worker from one card to the next: (field, what changed)."""
    found = []
    for field, (name, lower_is_worse, shown) in _RATE_FIELDS.items():
        new, old = getattr(card, field), getattr(previous, field)
        if new is None or old is None or new == old or (new < old) != lower_is_worse:
            continue
        found.append((field, f"{name.capitalize()} went from {shown(old)} to {shown(new)}"))
    return found


def _rate_changes(report: AuditReport, card: RateCard, previous: RateCard | None, on: date, orders: int | None):
    if previous is None or on - card.effective_from > RULE_CHANGE_WINDOW:
        return
    change = _adder(report, FindingCategory.RULE_CHANGE)
    for field, what in worse_terms(card, previous):
        detail = f"{what} since {_day(card.effective_from, year=True)}."
        # Only a cut minimum has a knowable cost: the difference on every order.
        amount = (previous.min_per_order - card.min_per_order) * orders if field == "min_per_order" and orders else None
        if amount and orders > 1:
            detail += f" On {orders} orders that's {rupees(amount)} less than the old minimum."
        change(FindingKind.RATE_CUT, amount, detail,
               _cite(card, "paid as the new rate card says; the rate itself was cut"))


def _cards_for(cards: list[RateCard], platform: Platform, on: date) -> tuple[RateCard | None, RateCard | None]:
    """The card in effect on a date, and the one it replaced."""
    history = sorted((c for c in cards if c.platform == platform and c.effective_from <= on),
                     key=lambda c: c.effective_from)
    return (history[-1] if history else None), (history[-2] if len(history) > 1 else None)


def _paid_km(o: Order, card: RateCard) -> Decimal | None:
    if card.paid_km == "drop":
        return o.drop_distance_km
    if o.pickup_distance_km is None or o.drop_distance_km is None:
        return None
    return o.pickup_distance_km + o.drop_distance_km


def _adder(report: AuditReport, category: FindingCategory):
    def add(kind: FindingKind, amount: Decimal | None, detail: str, rule: str) -> None:
        report.findings.append(Finding(kind=kind, category=category, amount=amount, detail=detail, rule=rule))
    return add


def _cite(card: RateCard, rule: str) -> str:
    return f"{card.platform.value.title()} rate card from {_day(card.effective_from, year=True)}: {rule}"
