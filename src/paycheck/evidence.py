"""Evidence agent: payout screenshot → structured data, via a Nemotron vision model.

The model only *reads* — it copies numbers off the screen. It never adds them up;
that's the Auditor's job. Three kinds of screen are read: a payout statement, one order's
pay, and the app's own rate card (Day 10), so the Auditor can check pay against the rules the
worker's app actually shows them instead of illustrative ones. Everything it returns is validated by Pydantic before
any other agent sees it, so a hallucinated or malformed value fails loudly here.

Models don't know when they can't read something, so code guards both sides:
an image-quality check before the model is called, and sanity checks after
(dates near today, totals that add up, two reads that agree). Anything odd
becomes a warning the worker sees in the confirmation step.
"""

import base64
import json
import re
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from paycheck.config import settings
from paycheck.i18n import day, tr
from paycheck.image_quality import quality_problem
from paycheck.llm import get_client
from paycheck.schemas import Order, PayoutStatement, RateCard, RateCardScreen

MOCKS = Path(__file__).resolve().parents[2] / "data" / "mock_screens"


class ScreenType(StrEnum):
    PAYOUT_STATEMENT = "payout_statement"  # weekly/daily settlement summary
    ORDER = "order"  # one order's pay breakdown
    RATE_CARD = "rate_card"  # the app's pay rules: minimum per order, per km, waiting pay
    UNKNOWN = "unknown"  # not a payout screen, or unreadable


class EvidenceResult(BaseModel):
    screen_type: ScreenType
    statement: PayoutStatement | None = None
    order: Order | None = None
    rate_card: RateCard | None = None
    rate_card_dated: bool = True  # False: the screen showed no start date, so the day it was read is used
    reason: str | None = None  # why nothing was extracted (UNKNOWN only)
    warnings: list[str] = Field(default_factory=list)  # things the worker should double-check


class EvidenceError(Exception):
    """The model's reply couldn't be turned into valid data."""


def _schema(model: type[BaseModel]) -> str:
    return json.dumps(model.model_json_schema(), separators=(",", ":"))


SYSTEM_PROMPT = f"""You read screenshots from Indian food and grocery delivery partner apps \
(Swiggy, Zomato, Blinkit, Zepto, Instamart) and copy the numbers into JSON.

Rules:
- Copy values exactly as shown. Do NOT calculate, total, or correct anything.
- Money: plain numbers without ₹ or commas, e.g. "4120.00". Deductions are positive amounts \
even if the screen shows a minus sign.
- If a field isn't shown, omit it. Never guess.
- Every earnings row (order pay, distance, surge, tips, long-distance...) goes in \
"earnings_lines" as {{"label": <row text>, "amount": <number>}}. Leave out order counts and \
incentives/bonuses. Omit "order_earnings"; it is added up later.
- Each deduction: "label" is the row text exactly as shown. "reason" only if the screen \
shows a separate explanation; otherwise omit it.
- An incentive/bonus/streak/milestone target goes in "incentives" with its target and \
completed order counts, the promised amount, and the amount actually paid.
- A rate card screen lists pay rules, not earnings. "paid_km" is "pickup_and_drop" only if the \
screen says pickup distance is paid too. "effective_from" only if the screen shows a start date.

Reply with ONLY one JSON object:
{{"screen_type": "payout_statement" | "order" | "rate_card" | "unknown", "data": <object or null>, \
"reason": <string or null>}}

- "payout_statement": data matches this JSON schema: {_schema(PayoutStatement)}
- "order": data matches this JSON schema: {_schema(Order)}
- "rate_card": data matches this JSON schema: {_schema(RateCardScreen)}
- "unknown": data is null and reason says why (not a payout screen, too blurry, cut off...).
"""

USER_PROMPT = "Extract the payout data from this screenshot."


def parse_model_json(raw: str) -> dict:
    """Pull the JSON object out of a model reply that may include reasoning or fences."""
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise EvidenceError(f"No JSON object in model reply: {raw[:200]!r}")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as e:
        raise EvidenceError(f"Model reply is not valid JSON: {e}") from e


def extract(
    image: bytes,
    mime: str = "image/png",
    client=None,
    model: str | None = None,
    reads: int = 1,
    today: date | None = None,
) -> EvidenceResult:
    """Read a screenshot. `reads=2` asks the model twice and flags fields that differ."""
    if problem := quality_problem(image):
        return EvidenceResult(screen_type=ScreenType.UNKNOWN, reason=problem)
    model = model or settings.vision_model
    if not model:
        raise EvidenceError("VISION_MODEL is not set — run scripts/check_llm.py to see available models")
    client = client or get_client()

    today = today or date.today()
    result = _read(image, mime, client, model, today)
    for _ in range(reads - 1):
        try:
            again = _read(image, mime, client, model, today)
        except EvidenceError:
            result.warnings.append("A second read of this screen failed, so it couldn't be double-checked.")
            continue
        if fields := _differences(result, again):
            result.warnings.append(f"I read the screen twice and got different values for {', '.join(fields)}. "
                                   "Please check those carefully.")
    result.warnings = sanity_warnings(result, today) + result.warnings
    return result


def _read(image: bytes, mime: str, client, model: str, today: date) -> EvidenceResult:
    data_url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": USER_PROMPT},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
    )
    reply = parse_model_json(response.choices[0].message.content or "")

    try:
        screen_type = ScreenType(reply.get("screen_type"))
        # Models often send `null` for "not shown"; treat it as omitted so defaults apply.
        data = {k: v for k, v in (reply.get("data") or {}).items() if v is not None}
        if screen_type == ScreenType.PAYOUT_STATEMENT:
            return EvidenceResult(screen_type=screen_type, statement=PayoutStatement(**data))
        if screen_type == ScreenType.ORDER:
            return EvidenceResult(screen_type=screen_type, order=Order(**data))
        if screen_type == ScreenType.RATE_CARD:
            return rate_card_result(RateCardScreen(**data), today)
        return EvidenceResult(screen_type=screen_type, reason=reply.get("reason") or "Unreadable")
    except (ValueError, TypeError, ValidationError) as e:
        raise EvidenceError(f"Extracted data failed validation: {e}") from e


def rate_card_result(screen: RateCardScreen, today: date) -> EvidenceResult:
    """The source is set here, never by the model: it's what makes the card evidence."""
    if not screen.has_rules:
        return EvidenceResult(screen_type=ScreenType.UNKNOWN, reason="I found no pay rates on this screen.")
    card = RateCard(**screen.model_dump(exclude={"effective_from"}), effective_from=screen.effective_from or today,
                    source=f"{screen.platform.value.title()} app rate card screen, sent by the worker on "
                           f"{_day(today, year=True)}")
    return EvidenceResult(screen_type=ScreenType.RATE_CARD, rate_card=card, rate_card_dated=screen.effective_from is not None)


def _flatten(value, prefix: str = "") -> dict[str, object]:
    if isinstance(value, dict):
        return {k: v for key, item in value.items() for k, v in _flatten(item, f"{prefix}.{key}".lstrip(".")).items()}
    if isinstance(value, list):
        return {k: v for i, item in enumerate(value) for k, v in _flatten(item, f"{prefix}[{i}]").items()}
    return {prefix: value}


def _differences(a: EvidenceResult, b: EvidenceResult) -> list[str]:
    if a.screen_type != b.screen_type:
        return ["the type of screen"]
    # Only fields the model read; totals and shortfalls computed from them would just repeat the diff.
    dump = dict(mode="json", include={"statement", "order", "rate_card"}, exclude_computed_fields=True)
    first, second = _flatten(a.model_dump(**dump)), _flatten(b.model_dump(**dump))
    return [key.split(".", 1)[-1] for key in sorted(first.keys() | second.keys()) if first.get(key) != second.get(key)]


def sanity_warnings(result: EvidenceResult, today: date) -> list[str]:
    """Checks a hallucinated or misread screen tends to fail. Warnings, not errors: the worker decides."""
    warnings = []
    if result.statement:
        s = result.statement
        dates = [s.period_start, s.period_end]
        if s.period_end - s.period_start > timedelta(days=31):
            warnings.append(f"The pay period looks too long ({_day(s.period_start)} to {_day(s.period_end, year=True)}).")
        if s.computed_net != s.reported_net:
            warnings.append(
                f"The numbers don't add up: earnings, bonuses and deductions come to {rupees(s.computed_net)}, "
                f"but the screen says {rupees(s.reported_net)} was paid. If I read them right, "
                "this could be money you're owed."
            )
    elif result.order:
        dates = [result.order.completed_at.date()]
    elif result.rate_card:
        # A future start date is normal (a change announced ahead); a very old one is a stale screen.
        dates = [min(result.rate_card.effective_from, today)]
        if not result.rate_card_dated:
            warnings.append("The screen doesn't say when these rates started, so I'll use them for work "
                            "from today on. If it shows a start date I missed, please tell me.")
    else:
        return warnings
    if max(dates) > today:
        warnings.append("The dates I read are in the future. Please check them.")
    if min(dates) < today - timedelta(days=365):
        warnings.append("The dates I read are more than a year old. Please check them.")
    return warnings


def rupees(amount: Decimal) -> str:
    """Indian format: ₹1,23,456 (paise only when there are some)."""
    whole, paise = divmod(abs(amount).quantize(Decimal("0.01")), 1)
    digits = str(int(whole))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        head = ",".join(re.findall(r"\d{1,2}", head[::-1]))[::-1]
        digits = f"{head},{tail}"
    return f"₹{digits}" + (f".{int(paise * 100):02d}" if paise else "")


def _day(d: date, year: bool = False) -> str:
    return f"{d.day} {d:%b}" + (f" {d.year}" if year else "")


def confirmation_text(result: EvidenceResult, language: str = "English") -> str:
    """What the worker is asked to confirm before anything is audited, in their language.
    Labels read off the screen (earnings lines, bonus names) stay as the app shows them."""
    def t(english: str, **values) -> str:
        return tr(language, english, **values)

    if result.screen_type == ScreenType.UNKNOWN:
        return t("I couldn't read this screenshot. {reason} Please send a clearer photo: the whole screen, "
                 "in focus, without glare.", reason=result.reason or "").replace("  ", " ")

    if result.statement:
        s = result.statement
        lines = [t("Here's what I read from your {platform} payout ({start} – {end}):", platform=s.platform.value.title(),
                   start=day(s.period_start, language), end=day(s.period_end, language, year=True))]
        if s.order_count is not None:
            lines.append(f"• {t('Orders')}: {s.order_count}")
        for line in s.earnings_lines:
            lines.append(f"• {line.label}: {rupees(line.amount)}")
        if not s.earnings_lines and s.order_earnings is not None:
            lines.append(f"• {t('Order earnings')}: {rupees(s.order_earnings)}")
        for i in s.incentives:
            lines.append("• " + t("Bonus – {name}: {done}/{target} orders, promised {promised}, paid {paid}",
                                  name=i.name, done=i.completed_orders, target=i.target_orders,
                                  promised=rupees(i.promised_amount), paid=rupees(i.paid_amount)))
        for d in s.deductions:
            name = d.label or d.reason or d.type.value.replace("_", " ")
            lines.append("• " + t("Deducted – {name}: {amount}", name=name, amount=rupees(d.amount))
                         + ("" if d.reason else t(" (no reason given)")))
        lines.append(f"• {t('Net paid')}: {rupees(s.reported_net)}")
    elif result.rate_card:
        c = result.rate_card
        lines = [t("Here's what I read from your {platform} rate card (from {day}):", platform=c.platform.value.title(),
                   day=day(c.effective_from, language, year=True))]
        if c.min_per_order is not None:
            lines.append("• " + t("Minimum per order: {amount}", amount=rupees(c.min_per_order)))
        if c.per_km is not None:
            lines.append("• " + t("Pay per km: {amount}, for pickup and drop distance" if c.paid_km == "pickup_and_drop"
                                  else "Pay per km: {amount}, for drop distance", amount=rupees(c.per_km)))
        if c.long_distance_pay is not None and c.long_distance_km is not None:
            lines.append("• " + t("Long-distance return pay: {amount} for drops over {km} km",
                                  amount=rupees(c.long_distance_pay), km=c.long_distance_km))
        if c.wait_pay_per_minute is not None:
            lines.append("• " + (t("Waiting pay: {amount} a minute after the first {minutes} minutes",
                                   amount=rupees(c.wait_pay_per_minute), minutes=c.free_wait_minutes)
                                 if c.free_wait_minutes is not None
                                 else t("Waiting pay: {amount} a minute", amount=rupees(c.wait_pay_per_minute))))
    else:
        o = result.order
        lines = [t("Here's what I read from your {platform} order {order} ({day}, {time}):",
                   platform=o.platform.value.title(), order=o.order_id,
                   day=day(o.completed_at.date(), language, year=True), time=f"{o.completed_at:%-I:%M %p}")]
        trip = [t("pickup {km} km", km=o.pickup_distance_km) if o.pickup_distance_km is not None else "",
                t("drop {km} km", km=o.drop_distance_km) if o.drop_distance_km is not None else "",
                t("waited {minutes} min", minutes=o.wait_minutes) if o.wait_minutes is not None else ""]
        if any(trip):
            lines.append(f"• {t('Trip')}: " + ", ".join(x for x in trip if x))
        for label, amount in [("Base pay", o.base_pay), ("Distance pay", o.distance_pay),
                              ("Waiting pay", o.wait_pay), ("Surge", o.surge_pay), ("Tip", o.tip)]:
            lines.append(f"• {t(label)}: {rupees(amount)}")
        lines.append(f"• {t('Total')}: {rupees(o.total_pay)}")

    if result.warnings:
        lines += ["", t("Please check:")] + [f"⚠ {w}" for w in result.warnings]
    lines += ["", t("Is this correct? Reply YES, or tell me what's different.")]
    return "\n".join(lines)


def mock_result(name: str, today: date) -> EvidenceResult:
    """A mock screen's ground truth, as the Evidence agent would return it after a perfect read."""
    data = json.loads((MOCKS / f"{name}.json").read_text())
    if "order_id" in data:
        return EvidenceResult(screen_type=ScreenType.ORDER, order=Order(**data))
    if "effective_from" in data:
        return rate_card_result(RateCardScreen(**data), today)
    return EvidenceResult(screen_type=ScreenType.PAYOUT_STATEMENT, statement=PayoutStatement(**data))
