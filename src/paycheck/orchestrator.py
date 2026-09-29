"""Orchestrator: one message in, one reply out. Decides which agent handles it.

It is the only part that talks to the worker, and the only part that remembers the
conversation (through Memory). The agents stay stateless: Evidence reads a screenshot,
the Auditor checks it, the Explainer words it. The chat channel (WhatsApp, Day 11) only
has to turn its webhook into a `Message` and send back `Reply.text`.

Routing is plain code, not an LLM. The worker's choices are few (send a screenshot, say
yes or no, ask for history, change language, ask for an appeal and approve it), so keywords
are enough, cost nothing, and behave the same every time. The two steps that must never be
skipped, the worker's YES before an audit and their SEND before an appeal counts as filed,
can't be talked around by a model misreading intent. They are different words on purpose:
a YES meant for a screenshot must never approve a complaint.
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from paycheck import advocate
from paycheck.advocate import Appeal, Ladder, clocks, how_to_file, load_ladder
from paycheck.auditor import AuditReport, FindingCategory, audit
from paycheck.evidence import EvidenceResult, ScreenType, confirmation_text, extract, rupees
from paycheck import explainer
from paycheck.explainer import Explanation
from paycheck.memory import Memory, SavedAppeal, SavedAudit

Intent = Literal["confirm", "reject", "send", "status", "escalate", "appeal", "history", "language", "help"]

CONFIRM = {"yes", "y", "ok", "okay", "correct", "right", "haan", "han", "ha", "haa", "ji", "sahi", "हाँ", "हां", "हा", "जी", "सही"}
REJECT = {"no", "n", "nope", "wrong", "incorrect", "nahi", "nahin", "galat", "नहीं", "नही", "ना", "गलत"}
SEND = {"send", "bhejo", "bhej", "भेजो", "भेज"}
STATUS = {"status", "deadline", "deadlines", "appeals", "complaints"}
ESCALATE = {"escalate", "next", "aage", "आगे"}
APPEAL = {"appeal", "complain", "complaint", "shikayat", "शिकायत"}
HISTORY = {"history", "audits", "owed", "total", "past", "summary", "hisaab", "हिसाब"}
LANGUAGES = {
    "english": "English", "hindi": "Hindi", "हिंदी": "Hindi", "हिन्दी": "Hindi",
    "kannada": "Kannada", "ಕನ್ನಡ": "Kannada", "bengali": "Bengali", "bangla": "Bengali", "বাংলা": "Bengali",
    "tamil": "Tamil", "தமிழ்": "Tamil", "telugu": "Telugu", "తెలుగు": "Telugu", "marathi": "Marathi", "मराठी": "Marathi",
}

HELP = ("Hi, I'm PayCheck. I check whether a delivery app paid you what its own rules say.\n\n"
        "• Send a screenshot of a payout or an order, and I'll check it.\n"
        "• Send HISTORY to see what I've checked and what you're owed.\n"
        "• Send APPEAL and I'll write the complaint for money you're owed.\n"
        "• Send STATUS to see your complaints and their deadlines.\n"
        "• Send a language name (Hindi, Kannada, Bengali...) to get reports in it.")


class Message(BaseModel):
    worker_id: str  # the channel's sender id, e.g. a WhatsApp number
    text: str | None = None
    image: bytes | None = None
    mime: str = "image/png"


class Reply(BaseModel):
    text: str
    agent: Literal["evidence", "auditor", "advocate", "memory", "orchestrator"]  # who produced it, for logs and the demo


def detect_intent(text: str) -> Intent:
    words = [w.strip("!.?,।:;\"'") for w in text.lower().split()]
    words = [w for w in words if w]
    if not words:
        return "help"
    if words[0] in CONFIRM:
        return "confirm"
    if words[0] in REJECT:
        return "reject"
    if words == [words[0]] and words[0] in SEND:  # approval must be the whole message, not "send history"
        return "send"
    for intent, keywords in (("status", STATUS), ("escalate", ESCALATE), ("appeal", APPEAL)):
        if any(w in keywords for w in words):
            return intent
    if any(w in LANGUAGES for w in words):
        return "language"
    if any(w in HISTORY for w in words):
        return "history"
    return "help"


class Orchestrator:
    def __init__(
        self,
        memory: Memory,
        read_screen: Callable[[bytes, str], EvidenceResult] | None = None,
        explain: Callable[[AuditReport, str], Explanation] | None = None,
        draft: Callable[[AuditReport, Ladder, str, str], Appeal] | None = None,
        state: str = "karnataka",  # per-worker state comes with onboarding; Bengaluru is the demo
        today: Callable[[], date] = date.today,
    ):
        self.memory = memory
        self.read_screen = read_screen or (lambda image, mime: extract(image, mime=mime, reads=2))
        self.explain = explain or (lambda report, language: explainer.explain(report, language=language))
        self.draft = draft or (lambda report, ladder, step, history: advocate.draft(report, ladder, step, history))
        self.ladder = load_ladder(state)
        self.today = today

    def handle(self, message: Message) -> Reply:
        if message.image:
            return self._screenshot(message)
        intent = detect_intent(message.text or "")
        return getattr(self, f"_{intent}")(message)

    def _screenshot(self, message: Message) -> Reply:
        try:
            result = self.read_screen(message.image, message.mime)
        except Exception:  # model down, bad JSON, ...: the worker just needs to know to retry
            return Reply(agent="evidence", text="Sorry, I couldn't read that screenshot just now. "
                                                "Please try again in a minute.")
        # A new screenshot replaces any read still waiting for a YES.
        self.memory.set_pending(message.worker_id, None if result.screen_type == ScreenType.UNKNOWN else result)
        return Reply(agent="evidence", text=confirmation_text(result))

    def _confirm(self, message: Message) -> Reply:
        result = self.memory.pending(message.worker_id)
        if result is None:
            return Reply(agent="orchestrator", text="There's nothing waiting to check. "
                                                    "Send me a screenshot of a payout or an order.")
        report = audit(result)
        saved = self.memory.save_audit(message.worker_id, report)
        self.memory.set_pending(message.worker_id, None)
        text = self.explain(report, self.memory.language(message.worker_id)).text
        if saved is None:
            text += ("\n\nYou already sent me this one, so I haven't counted it again. "
                     "Send HISTORY to see everything I've checked.")
        elif report.total_owed:
            text += f"\n\nReply APPEAL and I'll write the complaint to {report.platform.value.title()} for you."
        return Reply(agent="auditor", text=text)

    def _reject(self, message: Message) -> Reply:
        if self.memory.discard_draft(message.worker_id):
            return Reply(agent="advocate", text="OK, I've thrown that draft away. Nothing was sent. "
                                                "Send APPEAL if you want a new one.")
        self.memory.set_pending(message.worker_id, None)
        return Reply(agent="orchestrator", text="OK, I've thrown that reading away. Please send a clearer "
                                                "screenshot of the whole screen and I'll read it again.")

    # --- Advocate: draft → worker approves with SEND → deadlines tracked → escalate ---

    def _appeal(self, message: Message) -> Reply:
        worker = message.worker_id
        filed = {a.audit_id for a in self.memory.appeals(worker)}
        owed = [a for a in self.memory.audits(worker) if a.total_owed and a.id not in filed]
        if not owed:
            text = ("You have no underpayment waiting for a complaint. Send STATUS to see complaints you've filed."
                    if filed else "I haven't found money you're owed yet. Send me a payout screenshot first.")
            return Reply(agent="advocate", text=text)
        return self._draft(worker, owed[-1], "in_app", "")

    def _escalate(self, message: Message) -> Reply:
        worker = message.worker_id
        latest = self._latest_by_audit(worker)
        for saved in reversed(latest):
            if nxt := self.ladder.next_step(saved.step):
                audit_ = next(a for a in self.memory.audits(worker) if a.id == saved.audit_id)
                history = f"{self.ladder.step(saved.step).name} on {_day(saved.filed_on)}"
                return self._draft(worker, audit_, nxt.id, history)
        return Reply(agent="advocate", text="There's nothing to escalate. Send APPEAL to start a complaint."
                     if not latest else "Your complaint is already at the last step, the Welfare Board. "
                                        "Its decision is final.")

    def _draft(self, worker: str, audit_: SavedAudit, step_id: str, history: str) -> Reply:
        appeal = self.draft(audit_.report, self.ladder, step_id, history)
        self.memory.save_draft(worker, audit_.id, appeal)
        step = self.ladder.step(step_id)
        lines = [f"Here's a draft complaint for {step.name}:", "", appeal.text, "",
                 "Nothing has been sent. Read it, then reply SEND to approve it (I'll tell you where to "
                 "file it and track the deadlines), or NO to throw it away."]
        today = self.today()
        if window := [c for c in clocks(self.ladder, step_id, audit_.report.issued_on, None,
                                        self._filed_on(worker, audit_.id), today)
                      if c.label.startswith("Last day")]:
            lines += ["", _clock_line(window[0])]
        return Reply(agent="advocate", text="\n".join(lines))

    def _send(self, message: Message) -> Reply:
        worker = message.worker_id
        draft = self.memory.draft(worker)
        if draft is None:
            return Reply(agent="advocate", text="There's no draft waiting. Send APPEAL and I'll write one.")
        today = self.today()
        self.memory.file_appeal(draft.id, today)
        self.memory.set_queue_status(draft.audit_id, "advocate", "appealed")
        step = self.ladder.step(draft.step)
        lines = [f"Approved. Now file it: {how_to_file(step, draft.appeal.platform)}", "", "Dates I'm tracking:"]
        lines += self._clocks(worker, draft.audit_id, draft.step, today)
        lines += ["", "Send STATUS any time. If it isn't fixed, send ESCALATE and I'll write the next complaint."]
        return Reply(agent="advocate", text="\n".join(lines))

    def _status(self, message: Message) -> Reply:
        worker = message.worker_id
        latest = self._latest_by_audit(worker)
        if not latest:
            return Reply(agent="advocate", text="You haven't filed any complaints yet. Send APPEAL to start one.")
        today = self.today()
        lines = []
        for saved in latest:
            a = saved.appeal
            lines += [f"{a.platform.title()} {a.subject}, {a.amount}: {self.ladder.step(saved.step).name}, "
                      f"filed {_day(saved.filed_on)}"]
            lines += self._clocks(worker, saved.audit_id, saved.step, today) + [""]
        return Reply(agent="advocate", text="\n".join(lines).strip())

    def _latest_by_audit(self, worker: str) -> list[SavedAppeal]:
        """Each complaint's furthest step (a later step replaces the one before)."""
        latest: dict[int, SavedAppeal] = {}
        for saved in self.memory.appeals(worker):
            latest[saved.audit_id] = saved
        return list(latest.values())

    def _filed_on(self, worker: str, audit_id: int) -> date | None:
        """When the latest step of this complaint was filed (the 'previous' step for a new one)."""
        filed = self.memory.appeals(worker, audit_id)
        return filed[-1].filed_on if filed else None

    def _clocks(self, worker: str, audit_id: int, step_id: str, today: date) -> list[str]:
        filed = self.memory.appeals(worker, audit_id)
        previous = filed[-2].filed_on if len(filed) > 1 else None
        audit_ = next(a for a in self.memory.audits(worker) if a.id == audit_id)
        return [_clock_line(c) for c in clocks(self.ladder, step_id, audit_.report.issued_on,
                                                filed[-1].filed_on, previous, today)]

    def _history(self, message: Message) -> Reply:
        audits = self.memory.audits(message.worker_id)
        if not audits:
            return Reply(agent="memory", text="You have no checks yet. Send me a payout screenshot to start.")
        owed = sum((a.total_owed for a in audits), Decimal("0"))
        lines = [f"I've checked {len(audits)} screenshot{'s' * (len(audits) > 1)} for you. In total you're owed {rupees(owed)}.", ""]
        for a in audits:
            status = f"{rupees(a.total_owed)} owed" if a.total_owed else "nothing owed"
            if lost := a.report.lost_to_rule_changes:
                status += f" (paid {rupees(lost)} less after a rate cut)"
            lines.append(f"• {a.platform.title()} {a.subject}: {status}")
        return Reply(agent="memory", text="\n".join(lines))

    def _language(self, message: Message) -> Reply:
        words = [w.strip("!.?,।:;\"'") for w in (message.text or "").lower().split()]
        language = next(LANGUAGES[w] for w in words if w in LANGUAGES)
        self.memory.set_language(message.worker_id, language)
        return Reply(agent="memory", text=f"OK. I'll write your reports in {language} from now on.")

    def _help(self, message: Message) -> Reply:
        return Reply(agent="orchestrator", text=HELP)



def _day(d: date | None) -> str:
    return f"{d:%a} {d.day} {d:%b}" if d else "?"


def _clock_line(c) -> str:
    when = ("today" if c.days_left == 0 else f"in {c.days_left} day{'s' * (c.days_left != 1)}" if c.days_left > 0
            else f"passed {-c.days_left} day{'s' * (c.days_left != -1)} ago")
    about = "about " if c.approximate else ""
    line = f"• {c.label}: {about}{_day(c.due)} ({when})"
    if c.days_left < 0 and c.label.startswith("Last day"):
        line += ". File anyway and ask them to accept it late"
    return line
