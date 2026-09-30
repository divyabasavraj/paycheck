import shutil
from types import SimpleNamespace

import pytest

from paycheck import voice
from paycheck.voice import speak, transcribe


class FakeASR:
    """Stands in for the Whisper endpoint: returns queued (text, language) pairs."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        text, language = self.results.pop(0)
        return SimpleNamespace(text=text, language=language)


def test_transcribe_returns_text_and_the_language_heard():
    asr = FakeASR((" हिसाब दिखाओ ", "hindi"))
    result = transcribe(b"ogg", "audio/ogg; codecs=opus", client=asr, model="whisper")
    assert (result.text, result.language) == ("हिसाब दिखाओ", "Hindi")
    call = asr.calls[0]
    assert call["file"][0] == "voice.ogg" and call["response_format"] == "verbose_json"
    assert "language" not in call  # detected, not assumed


def test_the_workers_language_is_passed_as_a_hint():
    asr = FakeASR(("ಸ್ಟೇಟಸ್", "kannada"))
    transcribe(b"ogg", language="Kannada", client=asr, model="whisper")
    assert asr.calls[0]["language"] == "kn"


def test_urdu_is_asked_again_in_devanagari():
    asr = FakeASR(("حساب دکھاؤ", "urdu"), ("हिसाब दिखाओ", "hindi"))
    result = transcribe(b"ogg", client=asr, model="whisper")
    assert (result.text, result.language) == ("हिसाब दिखाओ", "Hindi")
    assert asr.calls[1]["language"] == "hi"


def test_speak_needs_a_voice(monkeypatch):
    assert speak("hello", "Klingon") is None
    monkeypatch.setattr(voice.shutil, "which", lambda name: None)  # e.g. a Linux server
    assert speak("hello", "Hindi") is None


@pytest.mark.skipif(not shutil.which("say"), reason="macOS voices only")
def test_speak_makes_an_audio_file():
    audio = speak("आपको ₹600 मिलने चाहिए।", "Hindi")
    assert audio and audio[4:8] == b"ftyp"  # an MP4/M4A container
