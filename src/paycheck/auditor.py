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
"""

import json
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from paycheck.evidence import EvidenceResult, _day, rupees
from paycheck.schemas import Order, PayoutStatement, Platform, RateCard

RATE_CARDS = Path(__file__).resolve().parents[2] / "data" / "rate_cards.json"
# Platforms round per order, so a gap smaller than this is noise, not underpayment.
TOLERANCE = Decimal("1.00")
# A rate change is news for this long; after that it's just the rate.
RULE_CHANGE_WINDOW = timedelta(days=90)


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


def audit(result: EvidenceResult, cards: list[RateCard] | None = None) -> AuditReport:
    """Audit a confirmed Evidence result."""
    cards = load_rate_cards() if cards is None else cards
    if result.statement:
        return audit_statement(result.statement, cards)
    if result.order:
        return audit_order(result.order, cards)
    raise ValueError("Nothing to audit: the screenshot wasn't read.")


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


def audit_order(o: Order, cards: list[RateCard]) -> AuditReport:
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

    if card.free_wait_minutes is not None and card.wait_pay_per_minute is not None and o.wait_minutes is not None:
        paid_minutes = max(o.wait_minutes - card.free_wait_minutes, 0)
        expected = card.wait_pay_per_minute * paid_minutes
        if expected - o.wait_pay > TOLERANCE:
            violation(FindingKind.WAIT_UNPAID, expected - o.wait_pay,
                      f"Waited {o.wait_minutes} min: {paid_minutes} min beyond the free "
                      f"{card.free_wait_minutes} should earn {rupees(expected)}, but {rupees(o.wait_pay)} was paid.",
                      _cite(card, f"{rupees(card.wait_pay_per_minute)}/min after {card.free_wait_minutes} min"))

    km = _paid_km(o, card)
    if card.per_km is not None and km is not None:
        expected = (card.per_km * km).quantize(Decimal("0.01"))
        why = f"{km} km × {rupees(card.per_km)} = {rupees(expected)}"
        rule = f"{rupees(card.per_km)} per km ({card.paid_km.replace('_', ' ')})"
        long_trip = (card.long_distance_km is not None and card.long_distance_pay is not None
                     and o.drop_distance_km is not None and o.drop_distance_km > card.long_distance_km)
        if long_trip:
            expected += card.long_distance_pay
            why += f", plus {rupees(card.long_distance_pay)} return pay for a drop over {card.long_distance_km} km"
            rule += f"; {rupees(card.long_distance_pay)} return pay over {card.long_distance_km} km"
        if expected - o.distance_pay > TOLERANCE:
            violation(FindingKind.DISTANCE_UNDERPAID, expected - o.distance_pay,
                      f"Distance pay should be {why}, but {rupees(o.distance_pay)} was paid.",
                      _cite(card, rule))

    _rate_changes(report, card, previous, o.completed_at.date(), orders=1)
    return report


# Rate card fields a worker loses from: name, whether lower is worse, how to show a value.
_RATE_FIELDS = {
    "min_per_order": ("minimum pay per order", True, rupees),
    "per_km": ("pay per km", True, rupees),
    "wait_pay_per_minute": ("waiting pay per minute", True, rupees),
    "long_distance_pay": ("long-distance return pay", True, rupees),
    "free_wait_minutes": ("unpaid waiting time", False, lambda v: f"{v} min"),
    "long_distance_km": ("distance before return pay", False, lambda v: f"{v} km"),
}


def _rate_changes(report: AuditReport, card: RateCard, previous: RateCard | None, on: date, orders: int | None):
    if previous is None or on - card.effective_from > RULE_CHANGE_WINDOW:
        return
    change = _adder(report, FindingCategory.RULE_CHANGE)
    for field, (name, lower_is_worse, shown) in _RATE_FIELDS.items():
        new, old = getattr(card, field), getattr(previous, field)
        if new is None or old is None or new == old or (new < old) != lower_is_worse:
            continue
        detail = f"{name.capitalize()} went from {shown(old)} to {shown(new)} since {_day(card.effective_from, year=True)}."
        # Only a cut minimum has a knowable cost: the difference on every order.
        amount = (old - new) * orders if field == "min_per_order" and orders else None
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
