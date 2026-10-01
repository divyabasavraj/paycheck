"""Day 11: WhatsApp channel. No call leaves the machine: Meta's API is an httpx MockTransport."""

import hashlib
import hmac
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from paycheck import main
from paycheck.channel import Incoming, Seen, respond, split
from paycheck.config import settings
from paycheck.advocate import draft
from paycheck.evidence import EvidenceResult, ScreenType
from paycheck.explainer import explain
from paycheck.memory import Memory
from paycheck.orchestrator import Orchestrator
from paycheck.schemas import PayoutStatement
from paycheck.voice import Transcript
from paycheck.whatsapp import WhatsApp, parse_webhook, verify_signature

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"
SECRET = "app-secret"
RIDER = "919876543210"


def truth(name="swiggy_weekly_missing_bonus"):
    data = json.loads((MOCKS / f"{name}.json").read_text())
    return EvidenceResult(screen_type=ScreenType.PAYOUT_STATEMENT, statement=PayoutStatement(**data))


def webhook(*messages, statuses=()):
    """The shape Meta posts (trimmed to what PayCheck reads)."""
    value = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "PNID"}}
    if messages:
        value["messages"] = list(messages)
    if statuses:
        value["statuses"] = list(statuses)
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": value}]}]}


def text_msg(body, id="wamid.1", sender=RIDER):
    return {"from": sender, "id": id, "timestamp": "1790000000", "type": "text", "text": {"body": body}}


def image_msg(id="wamid.img", media="MEDIA1"):
    return {"from": RIDER, "id": id, "type": "image", "image": {"id": media, "mime_type": "image/jpeg"}}


def audio_msg(id="wamid.voice", media="MEDIA2"):
    return {"from": RIDER, "id": id, "type": "audio",
            "audio": {"id": media, "mime_type": "audio/ogg; codecs=opus", "voice": True}}


def sign(body: bytes, secret=SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# --- Signature ----------------------------------------------------------------------------

def test_signature_checks():
    body = b'{"a":1}'
    assert verify_signature(body, sign(body), SECRET)
    assert not verify_signature(body + b" ", sign(body), SECRET)  # body changed
    assert not verify_signature(body, sign(body, "other"), SECRET)  # wrong secret
    assert not verify_signature(body, None, SECRET)
    assert not verify_signature(body, sign(body).removeprefix("sha256="), SECRET)
    assert not verify_signature(body, sign(body, ""), "")  # no secret configured: nothing is trusted


# --- Parsing Meta's webhook ---------------------------------------------------------------

def test_parses_text_image_and_voice():
    found = parse_webhook(webhook(text_msg("YES"), image_msg(), audio_msg()))
    assert [(m.kind, m.sender) for m in found] == [("text", RIDER), ("image", RIDER), ("audio", RIDER)]
    assert found[0].text == "YES"
    assert (found[1].media_id, found[1].mime) == ("MEDIA1", "image/jpeg")
    assert found[2].mime == "audio/ogg; codecs=opus"


def test_screenshot_sent_as_a_file_is_an_image_but_a_pdf_is_not():
    doc = lambda mime: {"from": RIDER, "id": mime, "type": "document", "document": {"id": "D", "mime_type": mime}}
    assert [m.kind for m in parse_webhook(webhook(doc("image/png"), doc("application/pdf")))] == ["image", "other"]


def test_button_and_unknown_types():
    button = {"from": RIDER, "id": "b", "type": "button", "button": {"text": "SEND", "payload": "x"}}
    sticker = {"from": RIDER, "id": "s", "type": "sticker", "sticker": {"id": "S"}}
    found = parse_webhook(webhook(button, sticker))
    assert (found[0].kind, found[0].text) == ("text", "SEND")
    assert found[1].kind == "other"


def test_delivery_receipts_are_not_messages():
    assert parse_webhook(webhook(statuses=[{"id": "wamid.1", "status": "read"}])) == []
    assert parse_webhook({}) == []


# --- Graph API calls ----------------------------------------------------------------------

class Graph:
    """A fake graph.facebook.com that records requests."""

    def __init__(self):
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v23.0/MEDIA1":
            return httpx.Response(200, json={"url": "https://lookaside.fbsbx.com/file?id=1", "mime_type": "image/jpeg"})
        if request.url.host == "lookaside.fbsbx.com":
            return httpx.Response(200, content=b"JPEGBYTES")
        if path == "/v23.0/PNID/media":
            return httpx.Response(200, json={"id": "UPLOADED"})
        if path == "/v23.0/PNID/messages":
            return httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})
        return httpx.Response(404)

    def sent(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests if r.url.path.endswith("/messages")]


@pytest.fixture
def graph():
    return Graph()


@pytest.fixture
def wa(graph):
    return WhatsApp(token="TOKEN", phone_number_id="PNID", version="v23.0",
                    http=httpx.Client(transport=httpx.MockTransport(graph)))


def test_media_is_fetched_in_two_authorised_calls(wa, graph):
    assert wa.fetch_media("MEDIA1") == (b"JPEGBYTES", "image/jpeg")
    assert len(graph.requests) == 2
    assert all(r.headers["authorization"] == "Bearer TOKEN" for r in graph.requests)


def test_send_text(wa, graph):
    wa.send_text(RIDER, "hello")
    [payload] = graph.sent()
    assert payload == {"messaging_product": "whatsapp", "recipient_type": "individual", "to": RIDER,
                       "type": "text", "text": {"body": "hello", "preview_url": False}}


def test_send_voice_uploads_then_sends(wa, graph):
    wa.send_voice(RIDER, b"M4A", "audio/mp4")
    upload, send = graph.requests
    assert upload.url.path == "/v23.0/PNID/media" and b"M4A" in upload.content
    assert json.loads(send.content)["audio"] == {"id": "UPLOADED"}


def test_api_errors_raise(graph):
    wa = WhatsApp(token="T", phone_number_id="WRONG", version="v23.0",
                  http=httpx.Client(transport=httpx.MockTransport(graph)))
    with pytest.raises(httpx.HTTPStatusError):
        wa.send_text(RIDER, "hi")


# --- Splitting long replies ---------------------------------------------------------------

def test_short_text_is_one_message():
    assert split("hi\nthere", 100) == ["hi\nthere"]


def test_long_text_splits_at_line_breaks_in_order():
    text = "\n".join(f"line {i:02d}" for i in range(30))  # 30 × 7 chars + newlines
    parts = split(text, 50)
    assert all(len(p) <= 50 for p in parts)
    assert "\n".join(parts) == text


def test_one_huge_line_is_cut_and_keeps_its_place():
    parts = split("intro\n" + "x" * 120 + "\nend", 50)
    assert all(len(p) <= 50 for p in parts)
    assert parts[0] == "intro" and parts[-1].endswith("end")
    assert "".join(parts).replace("\n", "") == "intro" + "x" * 120 + "end"


# --- The channel layer --------------------------------------------------------------------

class FakeChannel:
    max_text = 4096

    def __init__(self, media=(b"IMG", "image/jpeg"), fail_media=False):
        self.media, self.fail_media = media, fail_media
        self.texts: list[tuple[str, str]] = []
        self.voices: list[tuple[str, bytes, str]] = []
        self.fetched: list[str] = []

    def fetch_media(self, media_id):
        self.fetched.append(media_id)
        if self.fail_media:
            raise httpx.ConnectError("down")
        return self.media

    def send_text(self, to, text):
        self.texts.append((to, text))

    def send_voice(self, to, audio, mime):
        self.voices.append((to, audio, mime))


def make_bot(memory=None, hear=None):
    return Orchestrator(memory or Memory(":memory:"), read_screen=lambda image, mime: truth(),
                        explain=lambda r, lang: explain(r, model="", language=lang),
                        draft=lambda r, ladder, step, history: draft(r, ladder, step, history, model=""),
                        today=lambda: date(2026, 9, 25), hear=hear)


def test_screenshot_then_yes_over_the_channel():
    bot, ch = make_bot(), FakeChannel()
    respond(bot, ch, Incoming(message_id="1", sender=RIDER, kind="image", media_id="M", mime="image/jpeg"), voice=lambda *a: None)
    assert ch.fetched == ["M"]
    assert "Is this correct?" in ch.texts[-1][1]
    respond(bot, ch, Incoming(message_id="2", sender=RIDER, kind="text", text="YES"), voice=lambda *a: None)
    assert "₹600" in ch.texts[-1][1]
    assert bot.memory.audits(RIDER)[0].total_owed == 600
    assert ch.voices == []  # typed, so no voice reply


def test_voice_note_gets_a_voice_reply():
    bot = make_bot(hear=lambda audio, mime, language: Transcript(text="हिसाब"))
    ch = FakeChannel(media=(b"OGG", "audio/ogg"))
    spoken = []

    def voice(text, language):
        spoken.append((text, language))
        return b"M4A"

    respond(bot, ch, Incoming(message_id="v", sender=RIDER, kind="audio", media_id="A", mime="audio/ogg"), voice=voice)
    assert "हिसाब" in ch.texts[-1][1]  # "I heard: ..." shown
    assert spoken[0][1] == "Hindi"  # Devanagari speech switched the worker to Hindi
    assert ch.voices == [(RIDER, b"M4A", "audio/mp4")]


def test_no_voice_available_still_sends_the_text():
    bot = make_bot(hear=lambda audio, mime, language: Transcript(text="help"))
    ch = FakeChannel(media=(b"OGG", "audio/ogg"))
    respond(bot, ch, Incoming(message_id="v", sender=RIDER, kind="audio", media_id="A"), voice=lambda *a: None)
    assert ch.texts and ch.voices == []


def test_failed_download_says_sorry_in_the_workers_language():
    bot, ch = make_bot(), FakeChannel(fail_media=True)
    bot.memory.set_language(RIDER, "Hindi")
    assert respond(bot, ch, Incoming(message_id="1", sender=RIDER, kind="image", media_id="M")) is None
    assert "स्क्रीनशॉट" in ch.texts[0][1]
    assert bot.memory.pending(RIDER) is None


def test_orchestrator_crash_still_gets_a_reply():
    bot, ch = make_bot(), FakeChannel()
    bot.handle = lambda message: (_ for _ in ()).throw(RuntimeError("boom"))
    assert respond(bot, ch, Incoming(message_id="1", sender=RIDER, kind="text", text="hi")) is None
    assert "something went wrong" in ch.texts[0][1]


def test_unsupported_message_gets_help():
    bot, ch = make_bot(), FakeChannel()
    respond(bot, ch, Incoming(message_id="1", sender=RIDER, kind="other"))
    assert "PayCheck" in ch.texts[0][1]


def test_long_reply_is_split_for_the_channel():
    bot, ch = make_bot(), FakeChannel()
    ch.max_text = 120
    respond(bot, ch, Incoming(message_id="1", sender=RIDER, kind="text", text="help"))
    assert len(ch.texts) > 1 and all(len(t) <= 120 for _, t in ch.texts)


def test_seen_drops_redeliveries_and_forgets_the_oldest():
    seen = Seen(size=2)
    assert seen.first_time("a") and not seen.first_time("a")
    seen.first_time("b"), seen.first_time("c")
    assert seen.first_time("a")  # pushed out, so new again


# --- The webhook, end to end --------------------------------------------------------------

@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_app_secret", SECRET)
    monkeypatch.setattr(settings, "whatsapp_verify_token", "my-verify-token")
    monkeypatch.setattr(main, "seen", Seen())
    bot, ch = make_bot(), FakeChannel()
    main.app.dependency_overrides[main.get_bot] = lambda: bot
    main.app.dependency_overrides[main.get_whatsapp] = lambda: ch
    yield TestClient(main.app), bot, ch
    main.app.dependency_overrides.clear()


def post(client, payload, signature=None):
    body = json.dumps(payload).encode()
    return client.post("/whatsapp", content=body, headers={
        "content-type": "application/json", "x-hub-signature-256": signature or sign(body)})


def test_webhook_verification(server):
    client, _, _ = server
    ok = client.get("/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "my-verify-token",
                                         "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = client.get("/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "guess", "hub.challenge": "1"})
    assert bad.status_code == 403


def test_verification_fails_closed_without_a_token(server, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_verify_token", "")
    client, _, _ = server
    assert client.get("/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "",
                                           "hub.challenge": "1"}).status_code == 403


def test_unsigned_post_is_rejected_and_not_handled(server):
    client, bot, ch = server
    assert post(client, webhook(text_msg("YES")), signature="sha256=00").status_code == 401
    assert ch.texts == []


def test_no_app_secret_means_no_webhook(server, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_app_secret", "")
    client, _, ch = server
    assert post(client, webhook(text_msg("hi"))).status_code == 503
    assert ch.texts == []


def test_whatsapp_chat_end_to_end(server):
    client, bot, ch = server
    assert post(client, webhook(image_msg())).status_code == 200
    assert "Is this correct?" in ch.texts[-1][1]
    post(client, webhook(text_msg("YES", id="wamid.2")))
    assert "APPEAL" in ch.texts[-1][1]
    post(client, webhook(text_msg("APPEAL", id="wamid.3")))
    post(client, webhook(text_msg("SEND", id="wamid.4")))
    assert "Approved" in ch.texts[-1][1]
    assert [a.step for a in bot.memory.appeals(RIDER)] == ["in_app"]
    assert {to for to, _ in ch.texts} == {RIDER}


def test_redelivered_message_is_handled_once(server):
    client, bot, ch = server
    post(client, webhook(image_msg()))
    post(client, webhook(text_msg("YES", id="wamid.yes")))
    replies = len(ch.texts)
    post(client, webhook(text_msg("YES", id="wamid.yes")))  # Meta retries the same message
    assert len(ch.texts) == replies


def test_receipts_are_acknowledged_and_ignored(server):
    client, _, ch = server
    assert post(client, webhook(statuses=[{"id": "x", "status": "delivered"}])).status_code == 200
    assert ch.texts == []


def test_health_reports_whatsapp(server):
    client, _, _ = server
    assert client.get("/health").json()["whatsapp"] in (True, False)
