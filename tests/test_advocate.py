import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from paycheck.advocate import Deadline, clocks, draft, due_date, load_ladder, template_body
from paycheck.auditor import audit
from paycheck.evidence import EvidenceResult, ScreenType
from paycheck.explainer import explain
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator, detect_intent
from paycheck.schemas import Order, PayoutStatement

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"
LADDER = load_ladder("karnataka")


def truth(name: str) -> EvidenceResult:
    data = json.loads((MOCKS / f"{name}.json").read_text())
    if "order_id" in data:
        return EvidenceResult(screen_type=ScreenType.ORDER, order=Order(**data))
    return EvidenceResult(screen_type=ScreenType.PAYOUT_STATEMENT, statement=PayoutStatement(**data))


BONUS = audit(truth("swiggy_weekly_missing_bonus"))  # ₹600 bonus not paid, payout ends Sun 20 Sep 2026
RATE_CUT = audit(truth("blinkit_weekly_rate_cut"))  # rule_change only: nothing to appeal


class FakeClient:
    def __init__(self, reply: str | Exception):
        self.reply, self.request = reply, None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.request = kwargs
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.reply))])


GOOD_BODY = ("I am a Swiggy delivery partner, [Partner ID]. My weekend bonus of ₹600 was not paid although "
             "I met the target. Please pay the ₹600 owed.")


# --- Deadlines ------------------------------------------------------------------------------

def test_the_ladder_goes_in_app_then_idrc_then_board():
    assert [s.id for s in LADDER.steps] == ["in_app", "idrc", "board"]
    assert LADDER.next_step("board") is None


def test_every_deadline_names_its_source():
    for step in LADDER.steps:
        for d in [*step.deadlines, *([step.file_within] if step.file_within else [])]:
            assert d.source.startswith("https://")


def test_unknown_state_has_no_ladder():
    with pytest.raises(ValueError, match="No escalation ladder"):
        load_ladder("goa")


SEVEN_WORKING = Deadline(label="x", days=7, working=True, source="s")


def test_worker_window_counts_saturdays_so_it_is_never_late():
    # Sun 20 Sep + 7 working days, Saturday counted: Mon 21 ... Sat 26, Mon 28.
    assert due_date(date(2026, 9, 20), SEVEN_WORKING, platform_side=False) == date(2026, 9, 28)


def test_platform_deadline_skips_saturdays_so_it_is_never_called_late_too_soon():
    assert due_date(date(2026, 9, 20), SEVEN_WORKING, platform_side=True) == date(2026, 9, 29)


def test_calendar_days():
    d = Deadline(label="x", days=45, working=False, source="s")
    assert due_date(date(2026, 9, 23), d, platform_side=True) == date(2026, 11, 7)


def test_idrc_window_is_shown_while_in_app_support_is_tried():
    [idrc] = clocks(LADDER, "in_app", issued=date(2026, 9, 20), filed=None, previous=None, today=date(2026, 9, 25))
    assert (idrc.label, idrc.due, idrc.days_left) == ("Last day to complain to the IDRC", date(2026, 9, 28), 3)


def test_filed_idrc_complaint_tracks_the_committee_and_the_board_window():
    got = clocks(LADDER, "idrc", issued=date(2026, 9, 20), filed=date(2026, 9, 23), previous=date(2026, 9, 21),
                 today=date(2026, 9, 29))
    assert [(c.label, c.due, c.approximate) for c in got] == [
        ("Action Taken Report due", date(2026, 10, 13), False),
        ("Last day to take it to the Welfare Board", date(2026, 10, 23), True),  # one secondary source only
        ("Final order due", date(2026, 11, 7), False),
    ]


# --- Drafting -------------------------------------------------------------------------------

def test_no_model_gives_the_template_with_every_violation():
    appeal = draft(BONUS, LADDER, model="")
    assert appeal.source == "template"
    assert "₹600" in appeal.text
    assert appeal.text.startswith("To: Swiggy partner support")


def test_checked_model_body_is_used():
    appeal = draft(BONUS, LADDER, client=FakeClient(GOOD_BODY), model="m")
    assert appeal.source == "model"
    assert GOOD_BODY in appeal.text


@pytest.mark.parametrize("body, why", [
    ("Please pay the ₹600 bonus plus ₹50 for the delay.", "₹50"),
    ("My bonus was not paid. Please fix it.", "left out"),
    ("Under Section 22 of the Act I am owed ₹600.", "cited law"),
    ("", "empty"),
])
def test_unsafe_model_body_falls_back_to_the_template(body, why):
    appeal = draft(BONUS, LADDER, client=FakeClient(body), model="m")
    assert appeal.source == "template"
    assert why in appeal.problem


def test_model_failure_falls_back_to_the_template():
    appeal = draft(BONUS, LADDER, client=FakeClient(RuntimeError("down")), model="m")
    assert appeal.source == "template" and "down" in appeal.problem


def test_the_law_comes_from_the_ladder_never_the_model():
    in_app = draft(BONUS, LADDER, "in_app", model="")
    idrc = draft(BONUS, LADDER, "idrc", client=FakeClient(GOOD_BODY), model="m")
    assert "Legal basis" not in in_app.text  # support agents don't need the Act
    assert "Section 22" in idrc.text and "kla.kar.nic.in" in idrc.text
    assert idrc.text.rstrip().endswith("as the Karnataka rules require.")
    assert idrc.text.startswith("To: The Internal Dispute Resolution Committee, Swiggy")


def test_only_the_law_that_fits_the_problem_is_cited():
    bonus = draft(BONUS, LADDER, "idrc", model="").text
    deduction = draft(audit(truth("zomato_weekly_unexplained_deduction")), LADDER, "idrc", model="").text
    assert "reason for any deduction" not in bonus
    assert "reason for any deduction" in deduction


def test_escalation_says_what_was_tried():
    assert "in-app support on Mon 21 Sep" in template_body(BONUS, "in-app support on Mon 21 Sep")
    client = FakeClient(GOOD_BODY)
    draft(BONUS, LADDER, "idrc", history="in-app support on Mon 21 Sep", client=client, model="m")
    assert "in-app support on Mon 21 Sep" in client.request["messages"][0]["content"]


def test_rate_changes_are_not_appealed():
    with pytest.raises(ValueError, match="Nothing to appeal"):
        draft(RATE_CUT, LADDER, model="")


# --- Chat flow: APPEAL → draft → SEND → deadlines → ESCALATE ---------------------------------

@pytest.mark.parametrize("body, intent", [
    ("appeal", "appeal"), ("I want to complain", "appeal"), ("शिकायत", "appeal"),
    ("send", "send"), ("SEND", "send"), ("bhejo", "send"),
    ("send history", "history"),  # approval must be the whole message
    ("status", "status"), ("appeal status", "status"), ("escalate", "escalate"),
])
def test_appeal_intents(body, intent):
    assert detect_intent(body) == intent


class Reader:
    def __init__(self, *names):
        self.results = [truth(n) for n in names]

    def __call__(self, image, mime):
        return self.results.pop(0)


@pytest.fixture
def chat():
    today = [date(2026, 9, 21)]
    bot = Orchestrator(Memory(":memory:"), read_screen=Reader("swiggy_weekly_missing_bonus", "blinkit_weekly_rate_cut"),
                       explain=lambda r, lang: explain(r, model="", language=lang),
                       draft=lambda r, ladder, step, history: draft(r, ladder, step, history, model=""),
                       today=lambda: today[0])

    def say(text=None, image=False):
        return bot.handle(Message(worker_id="w1", text=text, image=b"png" if image else None))

    say.bot, say.today = bot, today
    return say


def test_audit_with_money_owed_offers_an_appeal(chat):
    chat(image=True)
    assert "Reply APPEAL" in chat("yes").text


def test_appeal_is_a_draft_until_the_worker_sends_it(chat):
    chat(image=True), chat("yes")
    reply = chat("appeal")
    assert reply.agent == "advocate"
    assert "Nothing has been sent" in reply.text and "₹600" in reply.text
    assert "Last day to complain to the IDRC: Mon 28 Sep (in 7 days)" in reply.text
    assert chat.bot.memory.appeals("w1") == []


def test_yes_does_not_approve_a_draft(chat):
    chat(image=True), chat("yes"), chat("appeal")
    chat("yes")
    assert chat.bot.memory.appeals("w1") == []
    assert chat.bot.memory.draft("w1") is not None


def test_no_throws_the_draft_away(chat):
    chat(image=True), chat("yes"), chat("appeal")
    assert "Nothing was sent" in chat("no").text
    assert "no draft waiting" in chat("send").text


def test_send_files_it_and_starts_the_clocks(chat):
    chat(image=True), chat("yes"), chat("appeal")
    reply = chat("send")
    assert "Open Help in the Swiggy partner app" in reply.text
    assert "Move to the next step if it isn't fixed by: Wed 23 Sep" in reply.text
    assert "Last day to complain to the IDRC: Mon 28 Sep" in reply.text
    [filed] = chat.bot.memory.appeals("w1")
    assert (filed.step, filed.filed_on) == ("in_app", date(2026, 9, 21))
    assert chat.bot.memory.queued("advocate") == []  # the finding is now being appealed


def test_status_counts_down(chat):
    chat(image=True), chat("yes"), chat("appeal"), chat("send")
    chat.today[0] = date(2026, 9, 29)
    text = chat("status").text
    assert "Swiggy payout 14 Sep – 20 Sep 2026, ₹600: In-app support, filed Mon 21 Sep" in text
    assert "(passed 1 day ago). File anyway" in text


def test_escalate_climbs_the_ladder(chat):
    chat(image=True), chat("yes"), chat("appeal"), chat("send")
    chat.today[0] = date(2026, 9, 23)
    reply = chat("escalate")
    assert "draft complaint for Internal Dispute Resolution Committee" in reply.text
    assert "In-app support on Mon 21 Sep" in reply.text
    assert "Section 22" in reply.text
    chat("send")
    assert "Action Taken Report due: Tue 13 Oct" in chat("status").text

    chat.today[0] = date(2026, 10, 14)
    assert "Welfare Board" in chat("escalate").text
    chat("send")
    assert "already at the last step" in chat("escalate").text


def test_nothing_to_appeal(chat):
    assert "Send me a payout screenshot first" in chat("appeal").text
    assert "haven't filed any complaints" in chat("status").text
    assert "nothing to escalate" in chat("escalate").text


def test_rate_cut_alone_is_not_appealable(chat):
    chat.bot.read_screen = Reader("blinkit_weekly_rate_cut")
    chat(image=True)
    assert "APPEAL" not in chat("yes").text
    assert "haven't found money you're owed" in chat("appeal").text
