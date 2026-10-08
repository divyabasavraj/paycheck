"""Day 23: the recorded demo's story plays through the real agents and says what the video says."""

from datetime import date

from paycheck import config
from paycheck.demo import STORY, Clock, demo_bot, message
from paycheck.evidence import MOCKS
from paycheck.memory import Memory
from paycheck.orchestrator import Orchestrator


def play() -> list:
    clock = Clock(STORY[0].on)
    bot = demo_bot(Memory(":memory:"), clock, offline=True)
    replies = []
    for beat in STORY:
        clock.day = beat.on
        replies.append(bot.handle(message("demo-sunil", beat)))
    return replies


def test_story_is_in_order_and_its_screens_exist():
    assert [b.on for b in STORY] == sorted(b.on for b in STORY)
    assert all((MOCKS / f"{b.screen}.json").exists() for b in STORY if b.screen)
    assert all(bool(b.text) != bool(b.screen) for b in STORY)


def test_story_plays_through_every_agent_in_hindi():
    replies = play()
    assert [r.agent for r in replies] == ["orchestrator", "evidence", "auditor", "advocate", "advocate", "advocate",
                                          "advocate", "advocate", "evidence", "auditor", "memory", "orchestrator"]
    assert all(r.language == "Hindi" for r in replies)


def test_story_shows_the_beats_the_video_narrates():
    r = play()
    assert "₹600 बकाया" in r[2].text  # Swiggy bonus found
    assert "To: Swiggy partner support" in r[3].text
    assert "निकल गई" not in r[4].text  # the pinned clock: no deadline has passed yet
    assert "28 सितंबर (7 दिन में)" in r[4].text  # IDRC window, 7 working days from the payout
    assert "Internal Dispute Resolution Committee" in r[6].text and "Section 22" in r[6].text
    assert "In-app support on Mon 21 Sep" in r[6].text  # the history goes up the ladder with it
    assert "13 अक्टूबर" in r[7].text  # Action Taken Report due, 14 working days
    assert "₹960" in r[9].text and "शिकायत (APPEAL)" not in r[9].text  # rate cut: collective, no appeal
    assert "/me#t=" in r[11].text


def test_demo_today_pins_the_default_clock(monkeypatch):
    monkeypatch.setattr(config.settings, "demo_today", date(2026, 9, 23))
    assert Orchestrator(Memory(":memory:")).today() == date(2026, 9, 23)
    monkeypatch.setattr(config.settings, "demo_today", None)
    assert config.today() == date.today()
