"""Day 10: the whole agent pipeline, end to end, with only the models faked.

Each test drives the Orchestrator the way a chat channel would: real mock PNGs go through the
real Evidence agent (image-quality guard, two reads, sanity checks), the worker confirms, the
Auditor checks, the Explainer and Advocate fall back to their templates (no model), and memory
is a SQLite file that survives a restart. The fake vision model answers with each screen's
ground truth, so a failure here is in the pipeline, not in a model's reading.
"""

import base64
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from paycheck.advocate import draft
from paycheck.auditor import audit_statement, load_rate_cards, with_worker_cards
from paycheck.evidence import ScreenType, confirmation_text, extract
from paycheck.explainer import explain
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator
from paycheck.schemas import PayoutStatement, Platform, RateCard

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"
MANIFEST = json.loads((MOCKS / "manifest.json").read_text())
TODAY = date(2026, 9, 25)
KINDS = {"payout_statement": ScreenType.PAYOUT_STATEMENT, "order": ScreenType.ORDER, "rate_card": ScreenType.RATE_CARD}
# What the Auditor should find owed on each screen with the built-in cards (scripts/audit_mocks.py).
OWED = {"swiggy_weekly_missing_bonus": "600", "zomato_weekly_unexplained_deduction": "150",
        "blinkit_weekly_rate_cut": "0", "zepto_weekly_clean": "0", "instamart_weekly_net_mismatch": "80",
        "swiggy_order_wait_unpaid": "17", "zomato_order_long_distance": "20"}


def png(name: str) -> bytes:
    return (MOCKS / f"{name}.png").read_bytes()


class FakeVision:
    """A vision model that reads every mock screen perfectly: it answers with the ground truth
    of whichever PNG it was sent. Counts calls, so the two-read check is visible."""

    def __init__(self):
        self.by_image = {base64.b64encode(png(s["name"])).decode(): s for s in MANIFEST if s["kind"] in KINDS}
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls += 1
        url = kwargs["messages"][1]["content"][1]["image_url"]["url"]
        screen = self.by_image[url.split(",", 1)[1]]
        truth = json.loads((MOCKS / f"{screen['name']}.json").read_text())
        reply = json.dumps({"screen_type": screen["kind"], "data": truth})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])


@pytest.fixture
def vision():
    return FakeVision()


@pytest.fixture
def db(tmp_path):
    return tmp_path / "paycheck.db"


def make_bot(db, vision, today=TODAY):
    """A fresh Orchestrator on the same database file: what a restarted server would build."""
    return Orchestrator(
        Memory(db),
        read_screen=lambda image, mime: extract(image, mime, client=vision, model="vl", reads=2, today=today),
        explain=lambda report, language: explain(report, model="", language=language),
        draft=lambda report, ladder, step, history: draft(report, ladder, step, history, model=""),
        today=lambda: today)


def send(bot, worker="rider", text=None, screen=None):
    return bot.handle(Message(worker_id=worker, text=text, image=png(screen) if screen else None))


# --- Every mock screen, image to report --------------------------------------------------

@pytest.mark.parametrize("name", [s["name"] for s in MANIFEST if s["kind"] in ("payout_statement", "order")])
def test_every_mock_screen_goes_from_image_to_audit(name, db, vision):
    bot = make_bot(db, vision)
    read = send(bot, screen=name)
    assert read.agent == "evidence"
    assert "Is this correct?" in read.text
    # A perfect read raises no warnings, except on the one screen whose numbers really don't add up.
    assert ("⚠" in read.text) == (name == "instamart_weekly_net_mismatch")
    assert vision.calls == 2  # read twice and compared

    report = send(bot, text="YES")
    assert report.agent == "auditor"
    [saved] = bot.memory.audits("rider")
    assert saved.total_owed == Decimal(OWED[name])
    assert ("APPEAL" in report.text) == (saved.total_owed > 0)


def test_blurry_screen_never_reaches_the_model(db, vision):
    bot = make_bot(db, vision)
    reply = send(bot, screen="swiggy_weekly_blurry")
    assert vision.calls == 0
    assert "couldn't read" in reply.text
    assert bot.memory.pending("rider") is None
    assert "nothing waiting" in send(bot, text="YES").text


# --- A rider's month: five screens, appeals, a restart, an escalation ---------------------

def test_full_journey_survives_restarts(db, vision):
    bot = make_bot(db, vision)
    for name in ("swiggy_weekly_missing_bonus", "zomato_weekly_unexplained_deduction", "blinkit_weekly_rate_cut",
                 "zepto_weekly_clean", "swiggy_order_wait_unpaid"):
        send(bot, screen=name)
        send(bot, text="YES")
    send(bot, screen="swiggy_weekly_missing_bonus")  # the same payout again
    assert "already sent me this one" in send(bot, text="YES").text

    history = send(bot, text="HISTORY").text
    assert "5 screenshots" in history and "₹767" in history  # 600 + 150 + 17, nothing double-counted
    assert "rate cut" in history  # Blinkit: paid right, but less than before
    assert [q.finding.kind for q in bot.memory.queued("collective", status="pooled")] == ["rate_cut"]

    # Appeal the newest underpayment, approve it, then the server restarts.
    drafted = send(bot, text="APPEAL")
    assert "SWG-88214" in drafted.text and "Nothing has been sent" in drafted.text
    assert "Approved" in send(bot, text="SEND").text

    bot = make_bot(db, vision, today=date(2026, 10, 3))
    status = send(bot, text="STATUS").text
    assert "SWG-88214" in status and "In-app support" in status

    escalated = send(bot, text="ESCALATE")
    assert "IDRC" in escalated.text or "Internal Dispute" in escalated.text
    assert "In-app support on" in escalated.text  # the complaint says what was already tried
    send(bot, text="SEND")
    steps = [a.step for a in bot.memory.appeals("rider")]
    assert steps == ["in_app", "idrc"]

    # The next APPEAL picks up the next unfiled underpayment, not the escalated one.
    assert "₹150" in send(bot, text="APPEAL").text


def test_two_riders_never_see_each_other(db, vision):
    bot = make_bot(db, vision)
    send(bot, worker="a", screen="swiggy_weekly_missing_bonus")
    send(bot, worker="b", screen="zepto_weekly_clean")
    send(bot, worker="a", text="YES")
    send(bot, worker="b", text="YES")
    assert "₹600" in send(bot, worker="a", text="HISTORY").text
    assert "₹600" not in send(bot, worker="b", text="HISTORY").text
    assert "haven't found" in send(bot, worker="b", text="APPEAL").text


def test_hindi_rider_full_flow(db, vision):
    bot = make_bot(db, vision)
    send(bot, text="हिंदी")
    read = send(bot, screen="swiggy_order_wait_unpaid").text
    assert "Is this correct?" not in read and "YES" in read  # asked in Hindi, reply word kept
    report = send(bot, text="हाँ").text
    assert "₹17" in report and "APPEAL" in report
    drafted = send(bot, text="शिकायत").text
    assert "अभी कुछ भेजा नहीं गया है" in drafted  # the instructions are Hindi...
    assert "SWG-88214" in drafted  # ...around an English complaint to the platform
    assert send(bot, text="भेजो").agent == "advocate"
    assert [a.step for a in bot.memory.appeals("rider")] == ["in_app"]


# --- Rate card fix #1: the worker's own app is the source ---------------------------------

def test_rate_card_screen_is_read_with_its_source(vision):
    result = extract(png("swiggy_rate_card"), client=vision, model="vl", reads=2, today=TODAY)
    assert result.screen_type == ScreenType.RATE_CARD
    card = result.rate_card
    assert card.platform == Platform.SWIGGY
    assert card.effective_from == date(2026, 9, 1)
    assert card.wait_pay_per_minute == Decimal("1.50") and card.free_wait_minutes == 5
    assert card.paid_km == "pickup_and_drop"
    assert card.source == "Swiggy app rate card screen, sent by the worker on 25 Sep 2026"
    assert result.warnings == []


def test_rate_card_confirmation_lists_every_rule(vision):
    result = extract(png("swiggy_rate_card"), client=vision, model="vl", today=TODAY)
    text = confirmation_text(result)
    for expected in ("Swiggy rate card (from 1 Sep 2026)", "Minimum per order: ₹25",
                     "Pay per km: ₹5, for pickup and drop distance", "₹1.50 a minute after the first 5 minutes",
                     "Reply YES"):
        assert expected in text
    hindi = confirmation_text(result, "Hindi")
    assert "रेट कार्ड" in hindi and "₹1.50" in hindi and "1 सितंबर 2026" in hindi


def model_reply(data: dict) -> FakeVision:
    """A vision model that always gives this one reply."""
    fake = FakeVision()
    reply = json.dumps(data)
    fake.chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])))
    return fake


def test_rate_card_without_a_start_date_uses_the_day_it_was_sent_and_says_so():
    fake = model_reply({"screen_type": "rate_card", "data": {"platform": "zomato", "min_per_order": "20"}})
    result = extract(png("swiggy_rate_card"), client=fake, model="vl", today=TODAY)
    assert result.rate_card.effective_from == TODAY
    assert any("doesn't say when these rates started" in w for w in result.warnings)


def test_rate_card_with_no_rates_is_not_a_rate_card():
    fake = model_reply({"screen_type": "rate_card", "data": {"platform": "zomato"}})
    result = extract(png("swiggy_rate_card"), client=fake, model="vl", today=TODAY)
    assert result.screen_type == ScreenType.UNKNOWN
    assert "no pay rates" in result.reason


def test_model_cannot_set_the_source():
    fake = model_reply({"screen_type": "rate_card",
                        "data": {"platform": "swiggy", "min_per_order": "30", "source": "Labour Department notification"}})
    result = extract(png("swiggy_rate_card"), client=fake, model="vl", today=TODAY)
    assert result.rate_card.source.startswith("Swiggy app rate card screen")


def test_confirmed_rate_card_replaces_the_illustrative_one(db, vision):
    bot = make_bot(db, vision)
    read = send(bot, screen="swiggy_rate_card")
    assert "rate card" in read.text and "Is this correct?" in read.text
    assert bot.memory.rate_cards("rider") == []  # nothing saved before YES

    saved = send(bot, text="YES")
    assert "Saved" in saved.text and "1 Sep 2026" in saved.text
    assert bot.memory.audits("rider") == []  # a rate card is not an audit

    send(bot, screen="swiggy_order_wait_unpaid")
    send(bot, text="YES")
    [audit] = bot.memory.audits("rider")
    # 27 min waited − 5 free = 22 × ₹1.50 = ₹33 (the illustrative card says ₹17)
    assert audit.total_owed == Decimal("33")
    assert "Swiggy app rate card screen" not in audit.report.findings[0].rule  # rule cites the card's date
    assert "rate card from 1 Sep 2026" in audit.report.findings[0].rule

    # Another rider without the card still gets the built-in one.
    send(bot, worker="other", screen="swiggy_order_wait_unpaid")
    send(bot, worker="other", text="YES")
    assert bot.memory.audits("other")[0].total_owed == Decimal("17")


def test_rate_card_no_throws_it_away(db, vision):
    bot = make_bot(db, vision)
    send(bot, screen="swiggy_rate_card")
    send(bot, text="NO")
    assert bot.memory.rate_cards("rider") == []


def test_rate_card_survives_a_restart_and_is_replaced_when_sent_again(db, vision):
    bot = make_bot(db, vision)
    send(bot, screen="swiggy_rate_card")
    send(bot, text="YES")
    send(bot, screen="swiggy_rate_card")
    send(bot, text="YES")
    assert len(make_bot(db, vision).memory.rate_cards("rider")) == 1


def test_own_cards_are_never_compared_with_illustrative_ones():
    # An illustrative ₹25 next to the app's real ₹20 must not look like a rate cut.
    built_in = load_rate_cards()
    own = RateCard(platform=Platform.BLINKIT, effective_from=date(2026, 9, 10), min_per_order=Decimal("20"))
    merged = with_worker_cards(built_in, [own])
    assert [c for c in merged if c.platform == Platform.BLINKIT] == [own]
    assert len([c for c in merged if c.platform == Platform.SWIGGY]) == 1  # other platforms untouched


def test_a_zero_deduction_row_is_not_a_finding():
    # Live run, Day 10: Nemotron sometimes reads Blinkit's "None  ₹0.00" row as a deduction.
    data = json.loads((MOCKS / "blinkit_weekly_rate_cut.json").read_text())
    data["deductions"] = [{"type": "other", "amount": "0", "label": "Adjustment"}]
    report = audit_statement(PayoutStatement(**data), load_rate_cards())
    assert report.total_owed == 0
