import json
from decimal import Decimal
from pathlib import Path

import pytest

from paycheck.evidence import EvidenceResult, ScreenType
from paycheck.explainer import explain
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator, detect_intent
from paycheck.schemas import Order, PayoutStatement

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"


def truth(name: str) -> EvidenceResult:
    data = json.loads((MOCKS / f"{name}.json").read_text())
    if "order_id" in data:
        return EvidenceResult(screen_type=ScreenType.ORDER, order=Order(**data))
    return EvidenceResult(screen_type=ScreenType.PAYOUT_STATEMENT, statement=PayoutStatement(**data))


class FakeReader:
    """Stands in for the Evidence agent: returns the next queued result per image."""

    def __init__(self, *results: EvidenceResult):
        self.results = list(results)
        self.calls = 0

    def __call__(self, image: bytes, mime: str) -> EvidenceResult:
        self.calls += 1
        return self.results.pop(0)


def template_explain(report, language):
    return explain(report, model="", language=language)  # no model → template, no network


@pytest.fixture
def memory():
    return Memory(":memory:")


def bot(memory, *results):
    return Orchestrator(memory, read_screen=FakeReader(*results), explain=template_explain)


def image(worker="w1"):
    return Message(worker_id=worker, image=b"png", mime="image/png")


def text(body, worker="w1"):
    return Message(worker_id=worker, text=body)


# --- Intent detection (code, not an LLM) -------------------------------------------------

@pytest.mark.parametrize("body, intent", [
    ("yes", "confirm"), ("YES!", "confirm"), ("haan", "confirm"), ("हाँ", "confirm"), ("ok", "confirm"),
    ("no", "reject"), ("nahi", "reject"), ("नहीं", "reject"), ("wrong", "reject"),
    ("history", "history"), ("my audits", "history"), ("how much am I owed", "history"),
    ("language hindi", "language"), ("हिंदी", "language"), ("kannada", "language"),
    ("help", "help"), ("hi", "help"), ("what is the weather", "help"),
])
def test_detect_intent(body, intent):
    assert detect_intent(body) == intent


# --- The main flow: screenshot → confirm → audit → report --------------------------------

def test_screenshot_is_read_and_held_for_confirmation(memory):
    reply = bot(memory, truth("swiggy_weekly_missing_bonus")).handle(image())
    assert reply.agent == "evidence"
    assert "Is this correct?" in reply.text
    assert memory.pending("w1") is not None
    assert memory.audits("w1") == []  # nothing audited before the worker says yes


def test_yes_runs_the_audit_and_explains_it(memory):
    b = bot(memory, truth("swiggy_weekly_missing_bonus"))
    b.handle(image())
    reply = b.handle(text("yes"))
    assert reply.agent == "auditor"
    assert "₹600" in reply.text
    assert memory.pending("w1") is None
    [saved] = memory.audits("w1")
    assert saved.total_owed == Decimal("600")


def test_no_discards_the_read(memory):
    b = bot(memory, truth("swiggy_weekly_missing_bonus"))
    b.handle(image())
    reply = b.handle(text("no"))
    assert memory.pending("w1") is None
    assert memory.audits("w1") == []
    assert "send" in reply.text.lower()


def test_yes_with_nothing_pending_asks_for_a_screenshot(memory):
    reply = bot(memory).handle(text("yes"))
    assert "screenshot" in reply.text.lower()
    assert memory.audits("w1") == []


def test_unreadable_screen_is_not_held(memory):
    blurry = EvidenceResult(screen_type=ScreenType.UNKNOWN, reason="Too blurry.")
    reply = bot(memory, blurry).handle(image())
    assert "couldn't read" in reply.text
    assert memory.pending("w1") is None


def test_reader_failure_gives_a_friendly_reply(memory):
    def broken(image, mime):
        raise RuntimeError("503 from the model")

    reply = Orchestrator(memory, read_screen=broken, explain=template_explain).handle(image())
    assert "try again" in reply.text.lower()
    assert memory.pending("w1") is None


# --- Findings are routed to the agent that handles them ----------------------------------

def test_violation_is_queued_for_the_advocate(memory):
    b = bot(memory, truth("zomato_weekly_unexplained_deduction"))
    b.handle(image())
    b.handle(text("yes"))
    [queued] = memory.queued("advocate")
    assert queued.worker_id == "w1"
    assert queued.finding.kind == "unexplained_deduction"
    assert memory.queued("collective") == []


def test_rule_change_is_queued_for_collective(memory):
    b = bot(memory, truth("blinkit_weekly_rate_cut"))
    b.handle(image())
    b.handle(text("yes"))
    # Collective Insights takes it straight into the pool (Day 17).
    assert [q.finding.kind for q in memory.queued("collective", status="pooled")] == ["rate_cut"]
    assert memory.queued("collective") == memory.queued("advocate") == []
    [pooled] = memory.pool()
    assert [f.kind for f in pooled.flags] == ["rate_cut"]
    assert pooled.rider == memory.pseudonym("w1") != "w1"


def test_clean_screen_queues_nothing(memory):
    b = bot(memory, truth("zepto_weekly_clean"))
    b.handle(image())
    b.handle(text("yes"))
    assert memory.queued("advocate") == memory.queued("collective") == []
    assert len(memory.audits("w1")) == 1


# --- Per-worker memory -------------------------------------------------------------------

def test_same_screen_twice_is_not_counted_twice(memory):
    b = bot(memory, truth("swiggy_weekly_missing_bonus"), truth("swiggy_weekly_missing_bonus"))
    b.handle(image())
    b.handle(text("yes"))
    b.handle(image())
    reply = b.handle(text("yes"))
    assert "already" in reply.text.lower()
    assert len(memory.audits("w1")) == 1
    assert len(memory.queued("advocate")) == 1


def test_history_totals_money_owed_across_audits(memory):
    b = bot(memory, truth("swiggy_weekly_missing_bonus"), truth("swiggy_order_wait_unpaid"))
    for _ in range(2):
        b.handle(image())
        b.handle(text("yes"))
    reply = b.handle(text("history"))
    assert reply.agent == "memory"
    assert "2" in reply.text and "₹617" in reply.text  # ₹600 bonus + ₹17 waiting pay


def test_history_shows_money_lost_to_rate_cuts(memory):
    b = bot(memory, truth("blinkit_weekly_rate_cut"))
    b.handle(image())
    b.handle(text("yes"))
    reply = b.handle(text("history"))
    assert "₹960 less after a rate cut" in reply.text


def test_history_when_empty(memory):
    reply = bot(memory).handle(text("history"))
    assert "no" in reply.text.lower()


def test_language_is_remembered_and_used(memory):
    seen = []

    def spy(report, language):
        seen.append(language)
        return template_explain(report, language)

    b = Orchestrator(memory, read_screen=FakeReader(truth("swiggy_weekly_missing_bonus")), explain=spy)
    b.handle(text("language hindi"))
    assert memory.language("w1") == "Hindi"
    b.handle(image())
    b.handle(text("haan"))
    assert seen == ["Hindi"]


def test_workers_are_kept_apart(memory):
    b = bot(memory, truth("swiggy_weekly_missing_bonus"))
    b.handle(image(worker="asha"))
    reply = b.handle(text("yes", worker="ravi"))
    assert "screenshot" in reply.text.lower()
    assert memory.pending("asha") is not None
    assert memory.audits("ravi") == []


def test_memory_survives_a_restart(tmp_path):
    path = tmp_path / "paycheck.db"
    b = bot(Memory(path), truth("swiggy_weekly_missing_bonus"))
    b.handle(image())  # pending, then the process restarts
    reply = bot(Memory(path)).handle(text("yes"))
    assert "₹600" in reply.text
    assert len(Memory(path).audits("w1")) == 1


def test_new_screenshot_replaces_the_pending_one(memory):
    b = bot(memory, truth("swiggy_weekly_missing_bonus"), truth("zepto_weekly_clean"))
    b.handle(image())
    b.handle(image())
    b.handle(text("yes"))
    [saved] = memory.audits("w1")
    assert saved.platform == "zepto"
