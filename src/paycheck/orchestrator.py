"""Orchestrator: one message in, one reply out. Decides which agent handles it.

It is the only part that talks to the worker, and the only part that remembers the
conversation (through Memory). The agents stay stateless: Evidence reads a screenshot,
the Auditor checks it, the Explainer words it. The chat channel (WhatsApp, Day 11) only
has to turn its webhook into a `Message`, send back `Reply.text`, and, when the worker spoke,
`voice.speak(Reply.speech, Reply.language)` as a voice note.

Routing is plain code, not an LLM. The worker's choices are few (send a screenshot, say
yes or no, ask for history, change language, ask for an appeal and approve it), so keywords
are enough, cost nothing, and behave the same every time. The two steps that must never be
skipped, the worker's YES before an audit and their SEND before an appeal counts as filed,
can't be talked around by a model misreading intent. They are different words on purpose:
a YES meant for a screenshot must never approve a complaint.

Languages (Day 9): replies come in the worker's language (i18n.py has the fixed lines by hand),
and the keywords work in Hindi, Bengali and Kannada, in their own scripts and in Latin letters.
A worker who writes or speaks in another script is switched to that language and told how to
switch back. Voice notes are transcribed first and then routed like typed text.
"""

from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from paycheck import advocate
from paycheck.advocate import Appeal, Ladder, clocks, how_to_file, load_ladder
from paycheck.auditor import AuditReport, RateCard, audit, load_rate_cards, with_worker_cards
from paycheck.config import settings
from paycheck.evidence import EvidenceResult, ScreenType, confirmation_text, extract, rupees
from paycheck import coach, config, explainer, gps
from paycheck.collective import contribution
from paycheck.explainer import Explanation
from paycheck.i18n import HELP, day, display_name, for_speech, script_language, tr
from paycheck.memory import Memory, SavedAppeal, SavedAudit
from paycheck.schemas import IST
from paycheck.trace import step, tracer
from paycheck.voice import Transcript, transcribe

Intent = Literal["confirm", "reject", "unclear", "send", "status", "escalate", "appeal", "trips", "page", "earnings",
                 "days", "history", "language", "help"]

# Keywords in English, Hindi, Bengali and Kannada: native script, Latin letters, and the English
# word as Whisper writes it when said aloud in that language ("YES" → "येस").
CONFIRM = {"yes", "y", "ok", "okay", "correct", "right", "haan", "han", "ha", "haa", "ji", "sahi",
           "हाँ", "हां", "हा", "जी", "सही", "येस", "ओके", "ठीक",
           "হ্যাঁ", "হাঁ", "হ্যা", "ঠিক", "ইয়েস", "ওকে", "hya", "thik",
           "ಹೌದು", "ಹೂಂ", "ಸರಿ", "ಯೆಸ್", "ಓಕೆ", "houdu", "howdu", "sari"}
REJECT = {"no", "n", "nope", "wrong", "incorrect", "nahi", "nahin", "galat", "नहीं", "नही", "ना", "गलत", "ग़लत", "नो",
          "না", "ভুল", "নো", "na", "bhul", "ಇಲ್ಲ", "ಬೇಡ", "ತಪ್ಪು", "ನೋ", "illa", "beda", "tappu"}
# A YES word next to one of these ("सही नहीं है", "ঠিক নয়", "ಸರಿ ಇಲ್ಲ") is not a yes.
NEGATION = REJECT | {"not", "नहीं", "मत", "নয়", "নেই", "নয়", "ಅಲ್ಲ", "ಇಲ್ಲ"}
SEND = {"send", "bhejo", "bhej", "भेजो", "भेज", "सेंड", "পাঠাও", "পাঠান", "সেন্ড", "pathao",
        "ಕಳುಹಿಸಿ", "ಕಳಿಸಿ", "ಸೆಂಡ್", "kalisi"}
STATUS = {"status", "deadline", "deadlines", "appeals", "complaints", "स्टेटस", "স্ট্যাটাস", "ಸ್ಟೇಟಸ್"}
ESCALATE = {"escalate", "next", "aage", "आगे", "এগোও", "এগিয়ে", "ಮುಂದೆ", "munde"}
APPEAL = {"appeal", "complain", "complaint", "shikayat", "शिकायत", "अपील", "অভিযোগ", "অ্যাপিল", "abhijog",
          "ದೂರು", "ಅಪೀಲ್", "dooru", "duru"}
TRIPS = {"trips", "trip", "gps", "shift", "ट्रिप", "शिफ्ट", "शिफ़्ट", "ট্রিপ", "শিফট", "ಟ್ರಿಪ್", "ಶಿಫ್ಟ್"}
PAGE = {"page", "dashboard", "पेज", "डैशबोर्ड", "পেজ", "ড্যাশবোর্ড", "ಪೇಜ್", "ಡ್ಯಾಶ್‌ಬೋರ್ಡ್"}
EARNINGS = {"earnings", "earning", "coach", "kamai", "kamaai", "कमाई", "आमदनी", "আয়", "আয়", "রোজগার", "rojgar",
            "ಗಳಿಕೆ", "ಸಂಪಾದನೆ", "galike", "sampadane"}
DAYS = {"days", "eshram", "e-shram", "benefits", "din", "दिन", "ई-श्रम", "ईश्रम", "দিন", "ই-শ্রম", "ದಿನ", "ದಿನಗಳು",
        "ಇ-ಶ್ರಮ್"}
HISTORY = {"history", "audits", "owed", "total", "past", "summary", "hisaab", "hisab", "हिसाब", "हिस्ट्री",
           "হিসাব", "হিশাব", "হিস্ট্রি", "ಲೆಕ್ಕ", "ಹಿಸ್ಟರಿ", "lekka"}
COACH_DAYS = 30  # the Coach looks at the last month

LANGUAGES = {
    "english": "English", "hindi": "Hindi", "हिंदी": "Hindi", "हिन्दी": "Hindi",
    "kannada": "Kannada", "ಕನ್ನಡ": "Kannada", "bengali": "Bengali", "bangla": "Bengali", "বাংলা": "Bengali",
    # said aloud while Whisper is set to another language: "Kannada" heard in Hindi, and so on
    "इंग्लिश": "English", "अंग्रेज़ी": "English", "अंग्रेजी": "English", "কন্নড়": "Kannada", "कन्नड़": "Kannada",
    "कन्नड": "Kannada", "बंगाली": "Bengali", "बांग्ला": "Bengali", "ইংলিশ": "English", "ইংরেজি": "English",
    "হিন্দি": "Hindi", "ಹಿಂದಿ": "Hindi", "ಇಂಗ್ಲಿಷ್": "English", "ಬೆಂಗಾಲಿ": "Bengali", "ಬಂಗಾಳಿ": "Bengali",
    "tamil": "Tamil", "தமிழ்": "Tamil", "telugu": "Telugu", "తెలుగు": "Telugu", "marathi": "Marathi", "मराठी": "Marathi",
}


class Message(BaseModel):
    worker_id: str  # the channel's sender id, e.g. a WhatsApp number
    text: str | None = None
    image: bytes | None = None
    mime: str = "image/png"
    audio: bytes | None = None  # a voice note
    audio_mime: str = "audio/ogg"  # WhatsApp voice notes are Ogg/Opus


class Reply(BaseModel):
    text: str
    agent: Literal["evidence", "auditor", "advocate", "coach", "memory", "orchestrator"]  # who produced it, for logs and the demo
    language: str = "English"
    speech: str | None = None  # set when the worker spoke: what to say back as a voice note
    heard: str | None = None  # the voice note as transcribed


def _words(text: str) -> list[str]:
    words = [w.strip("!.?,।:;\"'“”") for w in text.lower().split()]
    return [w for w in words if w]


def detect_intent(text: str) -> Intent:
    words = _words(text)
    if not words:
        return "help"
    if words[0] in CONFIRM:
        # "sahi nahi hai" starts with a yes word. Guessing either way could audit a misread or
        # throw away a good one, so ask.
        return "unclear" if any(w in NEGATION for w in words[1:]) else "confirm"
    if words[0] in REJECT:
        return "reject"
    if words == [words[0]] and words[0] in SEND:  # approval must be the whole message, not "send history"
        return "send"
    for intent, keywords in (("status", STATUS), ("escalate", ESCALATE), ("appeal", APPEAL), ("trips", TRIPS), ("page", PAGE),
                             ("earnings", EARNINGS), ("days", DAYS)):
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
        today: Callable[[], date] = config.today,
        hear: Callable[[bytes, str, str], Transcript] | None = None,
        cards: list[RateCard] | None = None,
    ):
        self.memory = memory
        self.read_screen = read_screen or (lambda image, mime: extract(image, mime=mime, reads=2))
        self.explain = explain or (lambda report, language: explainer.explain(report, language=language))
        self.draft = draft or (lambda report, ladder, step, history: advocate.draft(report, ladder, step, history))
        self.ladder = load_ladder(state)
        self.today = today
        self.hear = hear or (lambda audio, mime, language: transcribe(audio, mime, language))
        self.cards = load_rate_cards() if cards is None else cards

    def handle(self, message: Message) -> Reply:
        run = tracer.start(message.worker_id)
        try:
            reply = self._handle(message)
            step("orchestrator", f"replied ({reply.agent}, {reply.language}, {len(reply.text)} characters)"
                 + (", with a voice note" if reply.speech else ""))
            return reply
        finally:
            tracer.end(run)

    def _handle(self, message: Message) -> Reply:
        worker = message.worker_id
        heard = notice = None
        if message.audio:
            try:
                heard = self.hear(message.audio, message.audio_mime, self.memory.language(worker)).text
            except Exception:  # ASR down or no key: text still works
                heard = ""
            if not heard:
                reply = Reply(agent="orchestrator", text=self._t(worker, "Sorry, I couldn't hear that voice note. "
                                                                         "Please try again, or type your message."))
                return self._finish(worker, reply, "", None)
            step("voice", f"heard “{heard}”")
            message = message.model_copy(update={"text": heard, "audio": None})

        if message.image:
            step("orchestrator", "screenshot received → Evidence agent")
            reply = self._screenshot(message)
        else:
            intent = detect_intent(message.text or "")
            step("orchestrator", f"“{(message.text or '')[:60]}” → intent {intent.upper()} (keywords, no model)")
            if intent != "language":  # a language request is its own, clearer switch
                notice = self._follow_script(worker, message.text or "")
            reply = getattr(self, f"_{intent}")(message)
        return self._finish(worker, reply, heard, notice)

    def _finish(self, worker: str, reply: Reply, heard: str | None, notice: str | None) -> Reply:
        """Add what was heard and any language switch, and the spoken version for a voice note."""
        language = self.memory.language(worker)
        body = [notice] if notice else []
        speech = reply.speech or reply.text
        text = "\n\n".join([*body, reply.text])
        if heard is not None:
            shown = [tr(language, "🎤 I heard: “{text}”", text=heard)] if heard else []
            text = "\n\n".join([*shown, text])
        return reply.model_copy(update={
            "text": text, "language": language, "heard": heard or None,
            "speech": for_speech("\n".join([*body, speech]), language) if heard is not None else None})

    def _follow_script(self, worker: str, text: str) -> str | None:
        """Writing (or speaking) in another script switches the reply language."""
        written = script_language(text)
        current = self.memory.language(worker)
        if written is None or written == current or (written == "Hindi" and current == "Marathi"):
            return None  # Latin letters say nothing; Marathi shares Hindi's script
        self.memory.set_language(worker, written)
        return tr(written, "I'll reply in {language} from now on. Send ENGLISH to switch back.",
                  language=display_name(written))

    def _t(self, worker: str, english: str, /, **values) -> str:
        return tr(self.memory.language(worker), english, **values)

    def _screenshot(self, message: Message) -> Reply:
        worker = message.worker_id
        try:
            result = self.read_screen(message.image, message.mime)
        except Exception as e:  # model down, bad JSON, ...: the worker just needs to know to retry
            step("evidence", f"couldn't read the screenshot: {type(e).__name__}")
            return Reply(agent="evidence", text=self._t(worker, "Sorry, I couldn't read that screenshot just now. "
                                                                "Please try again in a minute."))
        read = result.statement or result.order or result.rate_card
        step("evidence", f"read a {result.screen_type.value.replace('_', ' ')}"
             + (f" from {read.platform.value.title()}" if read else f": {result.reason or 'nothing readable'}")
             + "; waiting for the worker's YES", warnings=result.warnings)
        # A new screenshot replaces any read still waiting for a YES.
        self.memory.set_pending(worker, None if result.screen_type == ScreenType.UNKNOWN else result)
        return Reply(agent="evidence", text=confirmation_text(result, self.memory.language(worker)))

    def _confirm(self, message: Message) -> Reply:
        worker = message.worker_id
        result = self.memory.pending(worker)
        if result is None:
            return Reply(agent="orchestrator", text=self._t(worker, "There's nothing waiting to check. "
                                                                    "Send me a screenshot of a payout or an order."))
        if result.rate_card:
            return self._save_rate_card(worker, result.rate_card)
        track = self._track_before(worker, result.order.completed_at) if result.order else None
        report = audit(result, with_worker_cards(self.cards, self.memory.rate_cards(worker)),
                       gps.trips(*track) if track else None)
        step("auditor", f"{report.subject}: {len(report.findings)} finding(s), {rupees(report.total_owed)} owed"
             + (f", {rupees(report.lost_to_rule_changes)} lost to a rate cut" if report.lost_to_rule_changes else "")
             + " (plain Python, no model)", findings=[f.kind.value for f in report.findings],
             gps=bool(track and track[1]))
        saved = self.memory.save_audit(worker, report)
        self.memory.save_orders(worker, [result.order] if result.order else result.statement.orders)
        if saved is not None:
            self._pool(worker, saved, report, result, track)
        self.memory.set_pending(worker, None)
        explained = self.explain(report, self.memory.language(worker))
        step("explainer", f"wrote the report in {self.memory.language(worker)}" if explained.source == "model"
             else f"used the fixed template: {(explained.problem or 'no model').rstrip('.')}", source=explained.source)
        text = explained.text
        if saved is None:
            text += "\n\n" + self._t(worker, "You already sent me this one, so I haven't counted it again. "
                                             "Send HISTORY to see everything I've checked.")
        elif report.total_owed:
            text += "\n\n" + self._t(worker, "Reply APPEAL and I'll write the complaint to {platform} for you.",
                                     platform=report.platform.value.title())
        return Reply(agent="auditor", text=text)

    def _track_before(self, worker: str, around: datetime) -> tuple[list[gps.Event], list[gps.Point]]:
        """Taps and fixes from the shift logger in the day before an order, to check the order against."""
        since = around - timedelta(days=1)
        return self.memory.track(worker, since=int(since.timestamp() * 1000))

    def _pool(self, worker: str, saved: SavedAudit, report: AuditReport, result: EvidenceResult,
              track: tuple[list[gps.Event], list[gps.Point]] | None) -> None:
        """Hand the audit to Collective Insights: the area, day and time of day, never who or exactly where."""
        span = None
        if result.order and track:
            span = next((s for s in coach.spans(*track, [result.order]) if s.order is not None), None)
        self.memory.add_to_pool([contribution(self.memory.pseudonym(worker), report, result.order,
                                              result.statement, span)])
        self.memory.set_queue_status(saved.id, "collective", "pooled")
        step("collective", "added to the anonymised pool" + (f" (area: {span.zone}, {span.slot})" if span else " (no GPS, no area)"))

    def _save_rate_card(self, worker: str, card: RateCard) -> Reply:
        self.memory.save_rate_card(worker, card)
        self.memory.set_pending(worker, None)
        return Reply(agent="auditor", text=self._t(
            worker, "Saved. I'll check your {platform} pay from {day} on against this rate card from your app.",
            platform=card.platform.value.title(), day=day(card.effective_from, self.memory.language(worker), year=True)))

    def _reject(self, message: Message) -> Reply:
        worker = message.worker_id
        if self.memory.discard_draft(worker):
            return Reply(agent="advocate", text=self._t(worker, "OK, I've thrown that draft away. Nothing was sent. "
                                                                "Send APPEAL if you want a new one."))
        self.memory.set_pending(worker, None)
        return Reply(agent="orchestrator", text=self._t(worker, "OK, I've thrown that reading away. Please send a "
                                                                "clearer screenshot of the whole screen and I'll "
                                                                "read it again."))

    def _unclear(self, message: Message) -> Reply:
        return Reply(agent="orchestrator", text=self._t(message.worker_id, "Sorry, I'm not sure if that means yes "
                                                                           "or no. Please reply with just YES or NO."))

    # --- Advocate: draft → worker approves with SEND → deadlines tracked → escalate ---

    def _appeal(self, message: Message) -> Reply:
        worker = message.worker_id
        filed = {a.audit_id for a in self.memory.appeals(worker)}
        owed = [a for a in self.memory.audits(worker) if a.total_owed and a.id not in filed]
        if not owed:
            text = ("You have no underpayment waiting for a complaint. Send STATUS to see complaints you've filed."
                    if filed else "I haven't found money you're owed yet. Send me a payout screenshot first.")
            return Reply(agent="advocate", text=self._t(worker, text))
        return self._draft(worker, owed[-1], "in_app", "")

    def _escalate(self, message: Message) -> Reply:
        worker = message.worker_id
        latest = self.latest_by_audit(worker)
        for saved in reversed(latest):
            if nxt := self.ladder.next_step(saved.step):
                audit_ = next(a for a in self.memory.audits(worker) if a.id == saved.audit_id)
                # The history goes into the complaint itself, which stays English.
                history = f"{self.ladder.step(saved.step).name} on {_day(saved.filed_on, 'English')}"
                return self._draft(worker, audit_, nxt.id, history)
        return Reply(agent="advocate", text=self._t(worker, "There's nothing to escalate. Send APPEAL to start a complaint."
                     if not latest else "Your complaint is already at the last step, the Welfare Board. "
                                        "Its decision is final."))

    def _draft(self, worker: str, audit_: SavedAudit, step_id: str, history: str) -> Reply:
        appeal = self.draft(audit_.report, self.ladder, step_id, history)
        self.memory.save_draft(worker, audit_.id, appeal)
        rung = self.ladder.step(step_id)
        step("advocate", f"drafted a {appeal.amount} complaint for {rung.name}; "
             + ("model wrote the body, every ₹ checked" if appeal.source == "model"
                else f"fixed template: {(appeal.problem or 'no model').rstrip('.')}") + ". Waiting for SEND", source=appeal.source)
        language = self.memory.language(worker)
        # The complaint goes to the platform, so it stays English; everything around it is translated.
        intro = tr(language, "Here's a draft complaint for {step}:", step=tr(language, rung.name))
        after = ["", tr(language, "Nothing has been sent. Read it, then reply SEND to approve it (I'll tell you "
                                  "where to file it and track the deadlines), or NO to throw it away.")]
        today = self.today()
        if window := [c for c in clocks(self.ladder, step_id, audit_.report.issued_on, None,
                                        self._filed_on(worker, audit_.id), today)
                      if c.label.startswith("Last day")]:
            after += ["", _clock_line(window[0], language)]
        return Reply(agent="advocate", text="\n".join([intro, "", appeal.text, *after]),
                     speech="\n".join([intro, *after]))  # nobody wants an English complaint read aloud

    def _send(self, message: Message) -> Reply:
        worker = message.worker_id
        draft = self.memory.draft(worker)
        if draft is None:
            return Reply(agent="advocate", text=self._t(worker, "There's no draft waiting. Send APPEAL and I'll write one."))
        today = self.today()
        self.memory.file_appeal(draft.id, today)
        self.memory.set_queue_status(draft.audit_id, "advocate", "appealed")
        rung = self.ladder.step(draft.step)
        step("advocate", f"worker approved; {rung.name} filed {today}, deadline clocks started")
        language = self.memory.language(worker)
        lines = [tr(language, "Approved. Now file it: {how}", how=how_to_file(rung, draft.appeal.platform, language)),
                 "", tr(language, "Dates I'm tracking:")]
        lines += self._clocks(worker, draft.audit_id, draft.step, today)
        lines += ["", tr(language, "Send STATUS any time. If it isn't fixed, send ESCALATE and I'll write "
                                   "the next complaint.")]
        return Reply(agent="advocate", text="\n".join(lines))

    def _status(self, message: Message) -> Reply:
        worker = message.worker_id
        latest = self.latest_by_audit(worker)
        if not latest:
            return Reply(agent="advocate", text=self._t(worker, "You haven't filed any complaints yet. "
                                                                "Send APPEAL to start one."))
        today = self.today()
        language = self.memory.language(worker)
        lines = []
        for saved in latest:
            a = saved.appeal
            lines += [tr(language, "{platform} {subject}, {amount}: {step}, filed {day}", platform=a.platform.title(),
                         subject=a.subject, amount=a.amount, step=tr(language, self.ladder.step(saved.step).name),
                         day=_day(saved.filed_on, language))]
            lines += self._clocks(worker, saved.audit_id, saved.step, today) + [""]
        return Reply(agent="advocate", text="\n".join(lines).strip())

    def latest_by_audit(self, worker: str) -> list[SavedAppeal]:
        """Each complaint's furthest step (a later step replaces the one before)."""
        latest: dict[int, SavedAppeal] = {}
        for saved in self.memory.appeals(worker):
            latest[saved.audit_id] = saved
        return list(latest.values())

    def _filed_on(self, worker: str, audit_id: int) -> date | None:
        """When the latest step of this complaint was filed (the 'previous' step for a new one)."""
        filed = self.memory.appeals(worker, audit_id)
        return filed[-1].filed_on if filed else None

    def clock_items(self, worker: str, audit_id: int, step_id: str, today: date) -> list[advocate.Clock]:
        """The dates that matter now for a filed complaint (also shown on the worker's page)."""
        filed = self.memory.appeals(worker, audit_id)
        previous = filed[-2].filed_on if len(filed) > 1 else None
        audit_ = next(a for a in self.memory.audits(worker) if a.id == audit_id)
        return clocks(self.ladder, step_id, audit_.report.issued_on, filed[-1].filed_on, previous, today)

    def _clocks(self, worker: str, audit_id: int, step_id: str, today: date) -> list[str]:
        language = self.memory.language(worker)
        return [_clock_line(c, language) for c in self.clock_items(worker, audit_id, step_id, today)]

    def _history(self, message: Message) -> Reply:
        worker = message.worker_id
        audits = self.memory.audits(worker)
        if not audits:
            return Reply(agent="memory", text=self._t(worker, "You have no checks yet. "
                                                              "Send me a payout screenshot to start."))
        owed = rupees(sum((a.total_owed for a in audits), Decimal("0")))
        header = ("I've checked 1 screenshot for you. In total you're owed {owed}." if len(audits) == 1
                  else "I've checked {n} screenshots for you. In total you're owed {owed}.")
        lines = [self._t(worker, header, n=len(audits), owed=owed), ""]
        for a in audits:
            status = (self._t(worker, "{amount} owed", amount=rupees(a.total_owed)) if a.total_owed
                      else self._t(worker, "nothing owed"))
            if lost := a.report.lost_to_rule_changes:
                status += self._t(worker, " (paid {lost} less after a rate cut)", lost=rupees(lost))
            lines.append(f"• {a.platform.title()} {a.subject}: {status}")
        return Reply(agent="memory", text="\n".join(lines))

    def _trips(self, message: Message) -> Reply:
        """The private link to the shift logger (shift.py). Each request makes a new one."""
        worker = message.worker_id
        about = self._t(worker, "Here's your private shift link. Open it on this phone when you start a shift: "
                                "for every order it logs how far you ride and how long you wait, so I can check "
                                "your km and waiting pay. Nothing is recorded until you agree on the first screen.")
        warning = self._t(worker, "Don't share this link: it opens your trips. Send TRIPS again for a new one, "
                                  "and the old one stops working.")
        link = f"{settings.public_url.rstrip('/')}/shift/#t={self.memory.new_shift_link(worker)}"
        return Reply(agent="orchestrator", text="\n\n".join([about, link, warning]),
                     speech="\n\n".join([about, warning]))  # a secret read aloud helps nobody

    def _page(self, message: Message) -> Reply:
        """The private link to the worker's own page on the dashboard: checks, complaints, deadlines."""
        worker = message.worker_id
        about = self._t(worker, "Here's your private page: everything I've checked for you, what you're owed, "
                                "and your complaints with their deadlines.")
        warning = self._t(worker, "Don't share this link: it opens your pay and complaints. Send PAGE again for a "
                                  "new one, and the old one stops working.")
        link = f"{settings.dashboard_url.rstrip('/')}/me#t={self.memory.new_page_link(worker)}"
        step("orchestrator", "made a new private page link (only its hash is stored)")
        return Reply(agent="orchestrator", text="\n\n".join([about, link, warning]),
                     speech="\n\n".join([about, warning]))

    # --- Coach: net ₹/hour after fuel, and days toward social security ---

    def _earnings(self, message: Message) -> Reply:
        worker = message.worker_id
        since = datetime.now(IST) - timedelta(days=COACH_DAYS)
        events, points = self.memory.track(worker, since=int(since.timestamp() * 1000))
        report = coach.coach(events, points, self.memory.orders(worker, since=since), settings.fuel_cost_per_km)
        step("coach", f"{report.total.orders} paid orders in {COACH_DAYS} days: "
             f"{rupees(report.total.per_hour or 0)}/hour after fuel, {report.unpaid} without a pay screenshot")
        return Reply(agent="coach", text=coach.coach_text(report, COACH_DAYS, self.memory.language(worker)))

    def _days(self, message: Message) -> Reply:
        worker = message.worker_id
        today = self.today()
        since = coach.year_start(today)
        start = int(datetime.combine(since, datetime.min.time(), IST).timestamp() * 1000)
        trips = gps.trips(*self.memory.track(worker, since=start))
        days = coach.engagement_days(self.memory.orders(worker), trips, today)
        step("coach", f"{days.total} days toward social security since {days.since}; qualifies: {days.qualifies}")
        return Reply(agent="coach", text=coach.days_text(days, self.memory.language(worker)))

    def _language(self, message: Message) -> Reply:
        language = next(LANGUAGES[w] for w in _words(message.text or "") if w in LANGUAGES)
        self.memory.set_language(message.worker_id, language)
        return Reply(agent="memory", text=tr(language, "OK. I'll write your reports in {language} from now on.",
                                             language=display_name(language)))

    def _help(self, message: Message) -> Reply:
        return Reply(agent="orchestrator", text=self._t(message.worker_id, HELP))



def _day(d: date | None, language: str) -> str:
    return day(d, language, weekday=True) if d else "?"


def _clock_line(c, language: str = "English") -> str:
    def t(english: str, **values) -> str:
        return tr(language, english, **values)

    n = abs(c.days_left)
    when = (t("today") if n == 0 else
            (t("in 1 day") if n == 1 else t("in {n} days", n=n)) if c.days_left > 0 else
            (t("passed 1 day ago") if n == 1 else t("passed {n} days ago", n=n)))
    about = t("about ") if c.approximate else ""
    line = f"• {t(c.label)}: {about}{_day(c.due, language)} ({when})"
    if c.days_left < 0 and c.label.startswith("Last day"):
        line += t(". File anyway and ask them to accept it late")
    return line
