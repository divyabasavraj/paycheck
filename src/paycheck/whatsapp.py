"""WhatsApp, through Meta's WhatsApp Cloud API: where most delivery riders already are.

Meta calls our webhook for every message a worker sends to the PayCheck number. The webhook
checks Meta's signature, turns each message into an `Incoming`, and the channel layer does
the rest. Replies go back through the Graph API: text, and a voice note when the worker spoke.

Screenshots and voice notes don't arrive in the webhook itself, only their media ids; the
bytes are fetched with two calls (id → short-lived URL → file), both with the access token.

For development Meta gives a free test number that can message up to five verified phones,
which is all the demo needs. Setup is in the README ("WhatsApp").
"""

import hashlib
import hmac
import logging
from typing import Any

import httpx

from paycheck.channel import MAX_MEDIA, Incoming, TooBig
from paycheck.config import settings

GRAPH = "https://graph.facebook.com"
log = logging.getLogger(__name__)


def verify_signature(body: bytes, header: str | None, app_secret: str) -> bool:
    """Meta signs each webhook body with the app secret (X-Hub-Signature-256: sha256=<hex>).
    Without this check anyone who finds the URL could post fake messages as any worker."""
    if not header or not header.startswith("sha256=") or not app_secret:
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def parse_webhook(payload: dict[str, Any]) -> list[Incoming]:
    """The worker messages in one webhook call. Delivery and read receipts are skipped, and so
    is a message in a shape we don't know: failing the whole call would make Meta resend it forever."""
    found = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                try:
                    found.append(_incoming(m))
                except (KeyError, TypeError, ValueError):
                    log.warning("Skipped a webhook message we couldn't parse (type %s)", m.get("type") if isinstance(m, dict) else "?")
    return found


def _incoming(m: dict[str, Any]) -> Incoming:
    base = dict(message_id=m["id"], sender=m["from"])
    kind = m.get("type")
    if kind == "text":
        return Incoming(**base, kind="text", text=m["text"]["body"])
    if kind in ("image", "audio"):
        return Incoming(**base, kind=kind, media_id=m[kind]["id"], mime=m[kind].get("mime_type"))
    # Some phones share a screenshot as a file rather than a photo.
    if kind == "document" and m["document"].get("mime_type", "").startswith("image/"):
        return Incoming(**base, kind="image", media_id=m["document"]["id"], mime=m["document"]["mime_type"])
    if kind == "button":  # a tapped quick-reply button carries its text
        return Incoming(**base, kind="text", text=m["button"].get("text", ""))
    return Incoming(**base, kind="other")


class WhatsApp:
    """The Cloud API calls PayCheck needs. Implements `channel.Channel`."""

    max_text = 4096  # WhatsApp's limit for one text message

    def __init__(self, token: str | None = None, phone_number_id: str | None = None,
                 version: str | None = None, http: httpx.Client | None = None):
        self.token = token if token is not None else settings.whatsapp_token
        self.phone_number_id = phone_number_id or settings.whatsapp_phone_number_id
        self.base = f"{GRAPH}/{version or settings.whatsapp_api_version}"
        self.http = http or httpx.Client(timeout=30)

    @property
    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def fetch_media(self, media_id: str) -> tuple[bytes, str]:
        meta = self.http.get(f"{self.base}/{media_id}", headers=self._auth)
        meta.raise_for_status()
        info = meta.json()
        if int(info.get("file_size") or 0) > max(MAX_MEDIA.values()):  # refuse before downloading it
            raise TooBig
        file = self.http.get(info["url"], headers=self._auth)
        file.raise_for_status()
        return file.content, info.get("mime_type") or file.headers.get("content-type", "application/octet-stream")

    def send_text(self, to: str, text: str) -> None:
        self._send(to, "text", {"body": text, "preview_url": False})

    def send_voice(self, to: str, audio: bytes, mime: str) -> None:
        upload = self.http.post(f"{self.base}/{self.phone_number_id}/media", headers=self._auth,
                                data={"messaging_product": "whatsapp", "type": mime},
                                files={"file": ("reply.m4a", audio, mime)})
        upload.raise_for_status()
        self._send(to, "audio", {"id": upload.json()["id"]})

    def _send(self, to: str, kind: str, content: dict[str, Any]) -> None:
        response = self.http.post(f"{self.base}/{self.phone_number_id}/messages", headers=self._auth,
                                  json={"messaging_product": "whatsapp", "recipient_type": "individual",
                                        "to": to, "type": kind, kind: content})
        response.raise_for_status()
