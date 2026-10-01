"""Core data schemas shared by all agents.

Money is always Decimal rupees — never float. The Evidence agent produces these
from screenshots; the Auditor does all arithmetic on them deterministically.
"""

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, computed_field, model_validator


def _parse_money(value: object) -> object:
    """Accept OCR-style strings like '₹1,250.00' or 'Rs 25'."""
    if isinstance(value, str):
        cleaned = re.sub(r"(₹|rs\.?|inr|,|\s)", "", value, flags=re.IGNORECASE)
        return cleaned or value
    return value


IST = ZoneInfo("Asia/Kolkata")


def _to_ist(value: datetime) -> datetime:
    """Screens show Indian clock time. Keep that clock time, whatever zone a model attached."""
    return value.replace(tzinfo=IST)


def _strip_hash(value: object) -> object:
    return value.strip().lstrip("#").strip() if isinstance(value, str) else value


Money = Annotated[Decimal, BeforeValidator(_parse_money), Field(ge=0, decimal_places=2)]
Km = Annotated[Decimal, Field(ge=0)]
ScreenTime = Annotated[datetime, AfterValidator(_to_ist)]

# Deduction labels that name no cause. "Adjustment ₹150" is unexplained, even if a model
# copies the label into `reason`.
VAGUE_LABELS = {"adjustment", "adjustments", "other", "others", "misc", "miscellaneous",
                "deduction", "deductions", "recovery", "debit", "charges"}


class Platform(StrEnum):
    SWIGGY = "swiggy"
    ZOMATO = "zomato"
    BLINKIT = "blinkit"
    ZEPTO = "zepto"
    INSTAMART = "instamart"
    RAPIDO = "rapido"
    UBER = "uber"
    OTHER = "other"


class DeductionType(StrEnum):
    PLATFORM_FEE = "platform_fee"
    PENALTY = "penalty"
    CASH_COLLECTED = "cash_collected"  # COD cash the rider holds, netted from payout
    TAX = "tax"
    OTHER = "other"


class Order(BaseModel):
    order_id: Annotated[str, BeforeValidator(_strip_hash)]
    platform: Platform
    completed_at: ScreenTime
    pickup_distance_km: Km | None = None
    drop_distance_km: Km | None = None
    wait_minutes: int | None = Field(default=None, ge=0)
    base_pay: Money = Decimal("0")
    distance_pay: Money = Decimal("0")
    wait_pay: Money = Decimal("0")
    surge_pay: Money = Decimal("0")
    tip: Money = Decimal("0")

    @computed_field
    @property
    def total_pay(self) -> Decimal:
        return self.base_pay + self.distance_pay + self.wait_pay + self.surge_pay + self.tip


class Deduction(BaseModel):
    type: DeductionType
    amount: Money
    label: str | None = None  # the row text exactly as shown, e.g. "Adjustment"
    reason: str | None = None  # what it's for; None = unexplained

    @model_validator(mode="after")
    def _explained_by_code_not_model(self) -> "Deduction":
        # A specific label ("Platform fee") explains itself; a vague one ("Adjustment") doesn't.
        # Code decides, because models don't agree on this.
        self.reason = self.reason or self.label
        if self.reason and self.reason.strip(" .:-").lower() in VAGUE_LABELS:
            self.reason = None
        return self


class EarningsLine(BaseModel):
    label: str
    amount: Money


class Incentive(BaseModel):
    name: str
    target_orders: int = Field(ge=0)
    completed_orders: int = Field(ge=0)
    promised_amount: Money
    paid_amount: Money = Decimal("0")

    @computed_field
    @property
    def target_met(self) -> bool:
        return self.completed_orders >= self.target_orders

    @computed_field
    @property
    def shortfall(self) -> Decimal:
        if not self.target_met:
            return Decimal("0")
        return max(self.promised_amount - self.paid_amount, Decimal("0"))


class PayoutStatement(BaseModel):
    """What one payout screen says (usually a weekly settlement).

    Weekly summary screens show totals (order_count, order_earnings) rather than
    every order, so `orders` is optional. This is what the Evidence agent extracts;
    it doesn't know who the worker is.
    """

    platform: Platform
    period_start: date
    period_end: date
    order_count: int | None = Field(default=None, ge=0)
    # Every earnings row on screen (order pay, distance, surge, tips), not incentives.
    earnings_lines: list[EarningsLine] = Field(default_factory=list)
    # All per-order pay before incentives and deductions. Summed from earnings_lines when
    # present: models reading a total tend to skip lines, code doesn't.
    order_earnings: Money | None = None
    orders: list[Order] = Field(default_factory=list)
    deductions: list[Deduction] = Field(default_factory=list)
    incentives: list[Incentive] = Field(default_factory=list)
    reported_net: Money  # what the platform says it paid

    @model_validator(mode="after")
    def _period_ordered(self) -> "PayoutStatement":
        if self.period_end < self.period_start:
            raise ValueError("period_end is before period_start")
        return self

    @model_validator(mode="after")
    def _sum_earnings_lines(self) -> "PayoutStatement":
        # A bonus row read as both an earnings line and an incentive would be counted twice.
        bonuses = {i.name.strip().lower() for i in self.incentives}
        self.earnings_lines = [line for line in self.earnings_lines if line.label.strip().lower() not in bonuses]
        if self.earnings_lines:
            self.order_earnings = sum((line.amount for line in self.earnings_lines), Decimal("0"))
        return self

    @computed_field
    @property
    def computed_net(self) -> Decimal:
        if self.orders:
            earned = sum((o.total_pay for o in self.orders), Decimal("0"))
        else:
            earned = self.order_earnings or Decimal("0")
        incentives = sum((i.paid_amount for i in self.incentives), Decimal("0"))
        deducted = sum((d.amount for d in self.deductions), Decimal("0"))
        return earned + incentives - deducted


class Payout(PayoutStatement):
    """A payout statement attributed to a specific worker."""

    worker_id: str


class RateRules(BaseModel):
    """A platform's per-order pay rules. Missing field = rule unknown = the Auditor skips that check."""

    min_per_order: Money | None = None
    per_km: Money | None = None
    paid_km: Literal["drop", "pickup_and_drop"] = "drop"
    long_distance_km: Km | None = None  # drops longer than this earn long_distance_pay
    long_distance_pay: Money | None = None
    free_wait_minutes: int | None = Field(default=None, ge=0)
    wait_pay_per_minute: Money | None = None

    @property
    def has_rules(self) -> bool:
        return any(getattr(self, f) is not None for f in RateRules.model_fields if f != "paid_km")


class RateCard(RateRules):
    """A platform's pay rules from a date on."""

    platform: Platform
    effective_from: date
    source: str = ""


class RateCardScreen(RateRules):
    """What a rate card screen in the worker's own app says. The Evidence agent reads this;
    code adds the source and, if the screen shows none, the start date."""

    platform: Platform
    effective_from: date | None = None
