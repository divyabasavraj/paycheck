"""The chat-channel layer: the same few steps for any messaging app.

A channel (WhatsApp today; Telegram or SMS later) only has to do three things: download the
media a worker sent, send text, and send a voice note. Everything else is here, once:
turn the incoming message into an Orchestrator `Message`, get the reply, split it to fit the
channel, and speak it back if the worker spoke. The Orchestrator never knows which app the
worker is on, and a new channel is one small class.
"""

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import BaseModel

from paycheck.i18n import tr
from paycheck.orchestrator import Message, Orchestrator, Reply
from paycheck.voice import speak

log = logging.getLogger(__name__)


class Incoming(BaseModel):
    """One message as a channel received it, before any media is downloaded."""

    message_id: str  # the channel's id, used to drop redeliveries
    sender: str  # becomes the worker_id
    kind: Literal["text", "image", "audio", "other"]
    text: str | None = None
    media_id: str | None = None
    mime: str | None = None


class Channel(Protocol):
    max_text: int  # longest message the app accepts

    def fetch_media(self, media_id: str) -> tuple[bytes, str]: ...
    def send_text(self, to: str, text: str) -> None: ...
    def send_voice(self, to: str, audio: bytes, mime: str) -> None: ...


class Seen:
    """Ids of messages already handled. Channels redeliver when unsure (WhatsApp retries a
    webhook it thinks failed), and a redelivered YES or SEND must not count twice."""

    def __init__(self, size: int = 10_000):
        self.ids: OrderedDict[str, None] = OrderedDict()
        self.size = size
        self.lock = threading.Lock()

    def first_time(self, message_id: str) -> bool:
        with self.lock:
            if message_id in self.ids:
                return False
            self.ids[message_id] = None
            if len(self.ids) > self.size:
                self.ids.popitem(last=False)
            return True


# The Orchestrator and its SQLite connection were written for one message at a time, so
# messages are handled one by one. Downloads and sends happen outside the lock. Enough for
# the demo; per-worker locks and a connection per thread come with hardening (Day 21).
_handling = threading.Lock()

SORRY = {
    "image": "Sorry, I couldn't read that screenshot just now. Please try again in a minute.",
    "audio": "Sorry, I couldn't hear that voice note. Please try again, or type your message.",
}
FAILED = "Sorry, something went wrong on my side. Please try again in a minute."


def respond(bot: Orchestrator, channel: Channel, incoming: Incoming,
            voice: Callable[[str, str], bytes | None] = speak) -> Reply | None:
    """Handle one incoming message end to end: download, route, reply. Never raises:
    a worker always hears back, even if only "please try again"."""
    worker = incoming.sender
    try:
        message = _message(channel, incoming)
    except Exception:
        log.exception("Couldn't download %s %s", incoming.kind, incoming.media_id)
        _send_text(channel, worker, tr(bot.memory.language(worker), SORRY[incoming.kind]))
        return None
    try:
        with _handling:
            reply = bot.handle(message)
    except Exception:
        log.exception("Orchestrator failed on message %s", incoming.message_id)
        _send_text(channel, worker, tr(bot.memory.language(worker), FAILED))
        return None

    _send_text(channel, worker, reply.text)
    if reply.speech:
        try:
            audio = voice(reply.speech, reply.language)
            if audio:
                channel.send_voice(worker, audio, "audio/mp4")
        except Exception:  # the text already went out; a missing voice note is not worth failing over
            log.exception("Couldn't send the voice reply")
    return reply


def _message(channel: Channel, incoming: Incoming) -> Message:
    if incoming.kind == "image":
        data, mime = channel.fetch_media(incoming.media_id)
        return Message(worker_id=incoming.sender, image=data, mime=incoming.mime or mime)
    if incoming.kind == "audio":
        data, mime = channel.fetch_media(incoming.media_id)
        return Message(worker_id=incoming.sender, audio=data, audio_mime=incoming.mime or mime)
    # "other" (a sticker, a location...) gets the help text, like any message PayCheck doesn't understand.
    return Message(worker_id=incoming.sender, text=incoming.text or "")


def _send_text(channel: Channel, to: str, text: str) -> None:
    for part in split(text, channel.max_text):
        channel.send_text(to, part)


def split(text: str, limit: int) -> list[str]:
    """Cut a long reply into messages under `limit`, at paragraph breaks, then line breaks."""
    if len(text) <= limit:
        return [text]
    parts, current = [], ""
    for line in text.split("\n"):
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) <= limit:
            current = candidate
            continue
        parts.append(current)
        while len(line) > limit:  # one line longer than a whole message: hard cut
            parts.append(line[:limit])
            line = line[limit:]
        current = line
    parts.append(current)
    return [p.strip("\n") for p in parts if p.strip()]
