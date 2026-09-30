"""Day 9: the whole chat in the worker's language, typed or spoken."""

import json
import re
from datetime import date
from pathlib import Path

import pytest

from paycheck.advocate import draft
from paycheck.evidence import EvidenceResult, ScreenType
from paycheck.explainer import explain
from paycheck.i18n import CATALOG, TRANSLATED
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator, detect_intent
from paycheck.schemas import PayoutStatement
from paycheck.voice import Transcript

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"


def truth(name):
    data = json.loads((MOCKS / f"{name}.json").read_text())
    return EvidenceResult(screen_type=ScreenType.PAYOUT_STATEMENT, statement=PayoutStatement(**data))


class Ear:
    """Stands in for Whisper: returns the next queued transcript, or raises if given an exception."""

    def __init__(self):
        self.queue = []
        self.languages = []

    def __call__(self, audio, mime, language):
        self.languages.append(language)
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return Transcript(text=item)


@pytest.fixture
def chat():
    ear = Ear()
    bot = Orchestrator(Memory(":memory:"), read_screen=lambda image, mime: truth("swiggy_weekly_missing_bonus"),
                       explain=lambda r, lang: explain(r, model="", language=lang),
                       draft=lambda r, ladder, step, history: draft(r, ladder, step, history, model=""),
                       today=lambda: date(2026, 9, 21), hear=ear)

    def say(text=None, image=False, voice=None):
        if voice is not None:
            ear.queue.append(voice)
            return bot.handle(Message(worker_id="w1", audio=b"ogg"))
        return bot.handle(Message(worker_id="w1", text=text, image=b"png" if image else None))

    say.bot, say.ear = bot, ear
    return say


# --- Keywords in every language ----------------------------------------------------------

@pytest.mark.parametrize("body, intent", [
    ("येस", "confirm"), ("हाँ, सही है", "confirm"), ("হ্যাঁ", "confirm"), ("ঠিক আছে", "confirm"), ("ಹೌದು", "confirm"),
    ("ना", "reject"), ("না", "reject"), ("ಇಲ್ಲ", "reject"), ("ತಪ್ಪು", "reject"),
    ("सही नहीं है", "unclear"), ("ঠিক নয়", "unclear"), ("ಸರಿ ಇಲ್ಲ", "unclear"), ("yes but not the bonus", "unclear"),
    ("भेजो।", "send"), ("পাঠাও", "send"), ("ಕಳುಹಿಸಿ", "send"), ("सेंड", "send"),
    ("हाँ भेज दो", "confirm"),  # SEND must be the whole message; a YES never files a complaint (tested below)
    ("मेरा बोनस नहीं आया, हिसाब दिखाओ", "history"), ("হিসাব দেখাও", "history"), ("ಲೆಕ್ಕ ತೋರಿಸಿ", "history"),
    ("शिकायत करो", "appeal"), ("অভিযোগ", "appeal"), ("ದೂರು ಕೊಡಿ", "appeal"),
    ("स्टेटस", "status"), ("ಮುಂದೆ", "escalate"),
    ("ಕನ್ನಡ", "language"), ("বাংলা", "language"),
])
def test_detect_intent_in_every_language(body, intent):
    assert detect_intent(body) == intent


def test_unclear_answer_keeps_the_reading_and_asks_again(chat):
    chat(image=True)
    reply = chat("correct but not really")
    assert "just YES or NO" in reply.text
    assert chat.bot.memory.pending("w1") is not None


# --- Language follows the worker ---------------------------------------------------------

def test_writing_in_hindi_switches_to_hindi(chat):
    reply = chat("हिसाब दिखाओ")
    assert chat.bot.memory.language("w1") == "Hindi"
    assert reply.language == "Hindi"
    assert reply.text.startswith("अब से मैं हिंदी में जवाब दूँगा। English में बदलने के लिए ENGLISH भेजें।")
    assert "अभी तक कोई जाँच नहीं हुई" in reply.text


def test_english_switches_back(chat):
    chat("हिसाब दिखाओ")
    assert chat("english").text == "OK. I'll write your reports in English from now on."
    assert chat("hisaab").language == "English"  # Latin letters don't switch anything


def test_marathi_worker_writing_devanagari_stays_marathi(chat):
    chat("marathi")
    chat("हिसाब")
    assert chat.bot.memory.language("w1") == "Marathi"


def test_choosing_a_language_answers_in_it(chat):
    assert chat("kannada").text == "ಸರಿ. ಇನ್ನು ಮುಂದೆ ನಿಮ್ಮ ವರದಿಗಳನ್ನು ಕನ್ನಡದಲ್ಲಿ ಬರೆಯುತ್ತೇನೆ."
    assert chat("bangla").text == "ঠিক আছে। এখন থেকে আপনার রিপোর্ট বাংলায় লিখব।"


# --- The whole flow in Hindi: no English sentence leaks ------------------------------------

def english_sentences(text: str) -> list[str]:
    """Catalog sentences (their fixed part before any placeholder) that appear untranslated."""
    found = []
    for english in CATALOG:
        fixed = re.split(r"\{[^}]*\}", english)[0].strip()
        if len(fixed) > 12 and fixed in text:
            found.append(fixed)
    return found


@pytest.mark.parametrize("language", TRANSLATED)
def test_full_flow_has_no_english_sentences(chat, language):
    chat(language.lower())
    complaints = []  # they go to Swiggy, so they stay English

    def say(*args, **kwargs):
        reply = chat(*args, **kwargs)
        if d := chat.bot.memory.draft("w1"):
            complaints.append(d.appeal.text)
        return reply

    replies = [say("help"), say(image=True), say("yes"), say("appeal"), say("send"),
               say("status"), say("history"), say("escalate"), say("no")]
    assert len(complaints) == 2 and "₹600" in replies[3].text and complaints[0] in replies[3].text
    for reply in replies:
        assert reply.language == language
        text = reply.text
        for complaint in complaints:
            text = text.replace(complaint, "")
        assert english_sentences(text) == [], (reply.agent, text[:200])


# --- Voice notes ---------------------------------------------------------------------------

def test_voice_yes_confirms_and_the_reply_is_spoken(chat):
    chat("hindi")
    chat(image=True)
    reply = chat(voice="हाँ, सही है।")
    assert reply.agent == "auditor"
    assert reply.heard == "हाँ, सही है।"
    assert reply.text.startswith("🎤 मैंने सुना: “हाँ, सही है।”")
    assert reply.speech and "600 रुपये" in reply.speech
    assert "₹" not in reply.speech and "🎤" not in reply.speech and "•" not in reply.speech


def test_whisper_gets_the_workers_language(chat):
    chat(voice="हिसाब")
    chat(voice="भेजो")
    assert chat.ear.languages == ["English", "Hindi"]  # detect first, then keep to Hindi


@pytest.mark.parametrize("body, language", [("कन्नड़", "Kannada"), ("ইংরেজি", "English"), ("ಹಿಂದಿ", "Hindi")])
def test_language_names_as_heard_in_another_language(chat, body, language):
    chat(body)
    assert chat.bot.memory.language("w1") == language


def test_speaking_hindi_switches_language(chat):
    reply = chat(voice="मेरा बोनस नहीं आया, हिसाब दिखाओ")
    assert reply.language == "Hindi" and reply.agent == "memory"
    assert "अब से मैं हिंदी में जवाब दूँगा" in reply.speech


def test_voice_draft_is_not_read_aloud_in_english(chat):
    chat(image=True), chat("yes")
    reply = chat(voice="appeal")
    complaint = chat.bot.memory.draft("w1").appeal.text
    assert complaint in reply.text
    assert complaint.splitlines()[0] not in reply.speech
    assert "reply SEND to approve" in reply.speech


def test_a_voice_yes_never_approves_a_complaint(chat):
    chat(image=True), chat("yes"), chat("appeal")
    chat(voice="हाँ भेज दो")
    assert chat.bot.memory.appeals("w1") == []
    chat(voice="भेजो।")
    assert len(chat.bot.memory.appeals("w1")) == 1


@pytest.mark.parametrize("failure", [RuntimeError("ASR down"), ""])
def test_unheard_voice_note_asks_to_retry(chat, failure):
    reply = chat(voice=failure)
    assert "couldn't hear that voice note" in reply.text
    assert reply.speech  # still spoken, so a worker who can't read hears it


def test_typed_messages_have_no_speech(chat):
    assert chat("help").speech is None
