"""Voice in, voice out. Many riders would rather talk than type, and some can't read well.

Voice note → text: Whisper through any OpenAI-compatible `/audio/transcriptions` endpoint
(Groq's free tier by default). Tested on Hindi, Bengali and Kannada clips: Hindi and Kannada
came back near word-perfect, Bengali with small spelling slips. The Orchestrator then routes
the text exactly like a typed message, and shows the worker what it heard, so a misheard
YES or SEND is visible before it counts.

The worker's language is passed to Whisper once they have one. Left to guess, Whisper heard
a one-word "भेजो" (SEND) as Korean and spoken Kannada as Telugu (live run, Day 9). Guessing is
only used while the worker is still on English, so their first Hindi voice note switches them.

Nemotron Omni (our vision model) can also hear audio, but it wrote Hindi in Latin letters
("hisab dikhao"), which the keyword router and the Hindi reports can't use. Whisper writes
each language in its own script and names the language it heard.

Text → voice reply: the Mac's own voices (Lekha for Hindi, Piya for Bengali, Soumya for
Kannada) through `say`. Free, offline and good enough for the demo. A Linux server has no
`say`, so `speak()` returns None there and the worker still gets the text; a hosted voice
comes with the deploy (Day 20).
"""

import shutil
import subprocess
import tempfile
from pathlib import Path

from openai import OpenAI
from pydantic import BaseModel

from paycheck.config import settings
from paycheck.i18n import CODES, for_speech

VOICES = {"English": "Rishi", "Hindi": "Lekha", "Bengali": "Piya", "Kannada": "Soumya", "Tamil": "Vani"}
EXTENSIONS = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a",
              "audio/aac": "m4a", "audio/wav": "wav", "audio/x-wav": "wav", "audio/webm": "webm"}


class Transcript(BaseModel):
    text: str
    language: str | None = None  # what Whisper heard, e.g. "Hindi"


def get_asr_client() -> OpenAI:
    key = settings.asr_api_key or settings.groq_api_key
    if not key:
        raise RuntimeError("Set ASR_API_KEY (or GROQ_API_KEY) in .env to transcribe voice notes")
    return OpenAI(base_url=settings.asr_base_url, api_key=key, max_retries=3, timeout=60)


def transcribe(audio: bytes, mime: str = "audio/ogg", language: str | None = None, client=None,
               model: str | None = None) -> Transcript:
    """Voice note → text in its own script. `language` is the worker's; English (or None)
    means detect it, so a new worker is switched just by speaking."""
    client = client or get_asr_client()
    name = f"voice.{EXTENSIONS.get(mime.split(';')[0].strip(), 'ogg')}"  # WhatsApp sends "audio/ogg; codecs=opus"

    def run(language: str | None = None) -> Transcript:
        extra = {"language": language} if language else {}
        r = client.audio.transcriptions.create(model=model or settings.asr_model, file=(name, audio),
                                               response_format="verbose_json", temperature=0, **extra)
        heard = getattr(r, "language", None)
        return Transcript(text=r.text.strip(), language=heard.title() if heard else None)

    hint = CODES.get(language) if language != "English" else None
    result = run(hint)
    # Spoken Hindi and Urdu are one language; Whisper sometimes picks Urdu and writes it in
    # Arabic script, which a Hindi-speaking rider can't read. Ask again for Devanagari.
    if result.language == "Urdu" and hint is None:
        result = run("hi")
        result.language = "Hindi"
    return result


def speak(text: str, language: str) -> bytes | None:
    """Text → an .m4a voice reply (WhatsApp accepts audio/mp4), or None if no voice is available."""
    voice = VOICES.get(language)
    if not voice or not shutil.which("say"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "reply.m4a"
        done = subprocess.run(["say", "-v", voice, "-o", str(out), "--file-format=m4af", "--data-format=aac",
                               for_speech(text, language)], capture_output=True, timeout=120)
        return out.read_bytes() if done.returncode == 0 and out.exists() else None
