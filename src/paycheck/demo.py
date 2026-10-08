"""The recorded demo's story (Day 23): one Hindi-speaking rider in Bengaluru, start to finish.

The rider rides for Swiggy and Blinkit. Swiggy didn't pay a weekend bonus, so PayCheck drafts a
complaint, the rider sends it, and two days later it goes up the Karnataka ladder to the
platform's Internal Dispute Resolution Committee. Blinkit paid by the rules, but the rules got
worse, which is a job for the Collective, not an appeal.

The clock is pinned to the days after the mock payout (week of 14-20 Sep 2026), so the deadlines
on screen are the ones a rider would really see. The agents are the real ones. Only the
screenshots come from the mocks' ground truth, and `offline` swaps the two writing models for
their templates. `scripts/demo.py` plays it; docs/DEMO.md is the video script around it.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from paycheck import advocate, explainer
from paycheck.evidence import mock_result
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator


@dataclass(frozen=True)
class Beat:
    on: date  # the day the rider sends it
    caption: str  # what the viewer is told (English subtitle / narration cue)
    text: str | None = None  # what the rider types (or says, with voice on)
    screen: str | None = None  # or a mock screenshot they send


MON, WED = date(2026, 9, 21), date(2026, 9, 23)

STORY = [
    Beat(MON, "Monday morning. Sunil writes in Hindi, so PayCheck answers in Hindi.", text="नमस्ते, मेरा पेमेंट चेक करो"),
    Beat(MON, "Last week's Swiggy payout screenshot.", screen="swiggy_weekly_missing_bonus"),
    Beat(MON, "PayCheck never audits a guess: the rider confirms what it read.", text="हाँ, सही है"),
    Beat(MON, "41 orders against a 40-order target, and the ₹600 bonus is missing. Plain Python found it.",
         text="शिकायत लिखो"),
    Beat(MON, "Nothing goes out until the rider says SEND. Then the deadline clocks start.", text="भेजो"),
    Beat(WED, "Two days later, still not paid.", text="स्टेटस"),
    Beat(WED, "Next rung: the Internal Dispute Resolution Committee that Karnataka's 2025 law requires.",
         text="आगे"),
    Beat(WED, "Sent. The platform now owes an Action Taken Report, and PayCheck tracks the date.", text="भेजो"),
    Beat(WED, "Now the Blinkit payout.", screen="blinkit_weekly_rate_cut"),
    Beat(WED, "Paid by the rules, but the rules got worse. No appeal for that: it goes to the Collective.",
         text="हाँ"),
    Beat(WED, "Everything so far, in one place.", text="हिसाब"),
    Beat(WED, "And a private link to the rider's own page.", text="पेज"),
]


class Clock:
    """A `today` the demo moves forward, beat by beat."""

    def __init__(self, start: date):
        self.day = start

    def __call__(self) -> date:
        return self.day


def demo_bot(memory: Memory, clock: Clock, offline: bool = False,
             hear: Callable | None = None) -> Orchestrator:
    """The real Orchestrator, reading mock screens perfectly, on the demo's clock."""
    writers = {}
    if offline:  # no model: the checked templates the agents fall back to anyway
        writers = {"explain": lambda report, language: explainer.explain(report, language=language, model=""),
                   "draft": lambda report, ladder, step, history: advocate.draft(report, ladder, step, history,
                                                                               model="")}
    return Orchestrator(memory, read_screen=lambda image, mime: mock_result(image.decode().removeprefix("mock:"),
                                                                            clock()),
                        today=clock, hear=hear, **writers)


def message(worker: str, beat: Beat) -> Message:
    if beat.screen:
        return Message(worker_id=worker, image=f"mock:{beat.screen}".encode())
    return Message(worker_id=worker, text=beat.text)
