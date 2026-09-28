"""Orchestrator: one message in, one reply out. Decides which agent handles it.

It is the only part that talks to the worker, and the only part that remembers the
conversation (through Memory). The agents stay stateless: Evidence reads a screenshot,
the Auditor checks it, the Explainer words it. The chat channel (WhatsApp, Day 11) only
has to turn its webhook into a `Message` and send back `Reply.text`.

Routing is plain code, not an LLM. The worker's choices are few (send a screenshot, say
yes or no, ask for history, change language), so keywords are enough, cost nothing, and
behave the same every time. The one step that must never be skipped, the worker's YES
before an audit, can't be talked around by a model misreading intent.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from paycheck.auditor import AuditReport, audit
from paycheck.evidence import EvidenceResult, ScreenType, confirmation_text, extract, rupees
from paycheck import explainer
from paycheck.explainer import Explanation
from paycheck.memory import Memory

Intent = Literal["confirm", "reject", "history", "language", "help"]

CONFIRM = {"yes", "y", "ok", "okay", "correct", "right", "haan", "han", "ha", "haa", "ji", "sahi", "हाँ", "हां", "हा", "जी", "सही"}
REJECT = {"no", "n", "nope", "wrong", "incorrect", "nahi", "nahin", "galat", "नहीं", "नही", "ना", "गलत"}
HISTORY = {"history", "audits", "owed", "total", "past", "summary", "hisaab", "हिसाब"}
LANGUAGES = {
    "english": "English", "hindi": "Hindi", "हिंदी": "Hindi", "हिन्दी": "Hindi",
    "kannada": "Kannada", "ಕನ್ನಡ": "Kannada", "bengali": "Bengali", "bangla": "Bengali", "বাংলা": "Bengali",
    "tamil": "Tamil", "தமிழ்": "Tamil", "telugu": "Telugu", "తెలుగు": "Telugu", "marathi": "Marathi", "मराठी": "Marathi",
}

HELP = ("Hi, I'm PayCheck. I check whether a delivery app paid you what its own rules say.\n\n"
        "• Send a screenshot of a payout or an order, and I'll check it.\n"
        "• Send HISTORY to see what I've checked and what you're owed.\n"
        "• Send a language name (Hindi, Kannada, Bengali...) to get reports in it.")


class Message(BaseModel):
    worker_id: str  # the channel's sender id, e.g. a WhatsApp number
    text: str | None = None
    image: bytes | None = None
    mime: str = "image/png"


class Reply(BaseModel):
    text: str
    agent: Literal["evidence", "auditor", "memory", "orchestrator"]  # who produced it, for logs and the demo


def detect_intent(text: str) -> Intent:
    words = [w.strip("!.?,।:;\"'") for w in text.lower().split()]
    words = [w for w in words if w]
    if not words:
        return "help"
    if words[0] in CONFIRM:
        return "confirm"
    if words[0] in REJECT:
        return "reject"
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
    ):
        self.memory = memory
        self.read_screen = read_screen or (lambda image, mime: extract(image, mime=mime, reads=2))
        self.explain = explain or (lambda report, language: explainer.explain(report, language=language))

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
        return Reply(agent="auditor", text=text)

    def _reject(self, message: Message) -> Reply:
        self.memory.set_pending(message.worker_id, None)
        return Reply(agent="orchestrator", text="OK, I've thrown that reading away. Please send a clearer "
                                                "screenshot of the whole screen and I'll read it again.")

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

