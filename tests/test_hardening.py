"""Day 21: hardening. Personal numbers masked, rate limits, bad input, and workers handled side by side."""

import json
import logging
import threading
import time

import pytest
from fastapi.testclient import TestClient

from paycheck import channel, main
from paycheck.channel import Incoming, respond
from paycheck.limits import Limits, RateLimiter
from paycheck.memory import Memory
from paycheck.redact import RedactingFilter, redact
from paycheck.trace import Tracer
from paycheck.whatsapp import parse_webhook

from test_whatsapp import RIDER, FakeChannel, make_bot, post, server, text_msg, webhook  # noqa: F401


# --- Masking personal numbers -------------------------------------------------------------------

@pytest.mark.parametrize("text, hidden", [
    ("call me on 9876543210", "9876543210"),
    ("call +91 98765 43210 please", "98765 43210"),
    ("+919876543210", "9876543210"),
    ("my aadhaar 2345 6789 0123", "2345 6789 0123"),
    ("aadhaar 234567890123", "234567890123"),
    ("refund to ravi.k@okaxis", "ravi.k@okaxis"),
    ("mail ravi@gmail.com", "ravi@gmail.com"),
    ("PAN ABCDE1234F", "ABCDE1234F"),
    ("card 4111-1111-1111-1111", "4111-1111-1111-1111"),
])
def test_personal_numbers_are_masked(text, hidden):
    assert hidden not in redact(text)


@pytest.mark.parametrize("text", [
    "₹1,250.50 owed for 21 Sep", "paid ₹600 on 2026-10-08 at 12:30", "order 4821 delivered 3.4 km",
    "IDRC within 7 working days", "YES", "हाँ, सही है ₹40",
])
def test_amounts_dates_and_words_are_left_alone(text):
    assert redact(text) == text


def test_live_view_never_shows_a_typed_phone_number():
    t = Tracer()
    run = t.start(RIDER)
    t.step("orchestrator", "“my number is 98765 43210” → intent HELP", said=["98765 43210"])
    t.end(run)
    s = t.since()[0]
    assert "43210" not in s.text and "43210" not in json.dumps(s.data)
    assert "[phone]" in s.text


def test_log_lines_and_tracebacks_are_masked(caplog):
    caplog.handler.addFilter(RedactingFilter())
    log = logging.getLogger("paycheck.test")
    try:
        raise ValueError("bad input from 9876543210")
    except ValueError:
        log.exception("failed for %s", "919876543210")
    assert "9876543210" not in caplog.text
    assert "[phone]" in caplog.text


# --- Rate limits ----------------------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_sliding_window_refuses_then_recovers():
    clock = Clock()
    limiter = RateLimiter(3, 60, clock)
    assert all(limiter.allow("a") for _ in range(3))
    assert not limiter.allow("a") and limiter.full("a")
    assert limiter.allow("b")  # per key
    clock.now += 61
    assert limiter.allow("a")


def test_forgets_idle_keys_so_memory_stays_bounded():
    clock = Clock()
    limiter = RateLimiter(1, 60, clock, max_keys=10)
    for i in range(10):
        limiter.allow(str(i))
    clock.now += 61
    limiter.allow("new")
    assert len(limiter._hits) == 1


def test_screenshots_have_their_own_daily_cap():
    limits = Limits(Clock())
    limits.by_kind["image"] = RateLimiter(2, 86_400)
    assert limits.check(RIDER, "image") is None and limits.check(RIDER, "image") is None
    assert limits.check(RIDER, "image") == "image"
    assert limits.check(RIDER, "text") is None  # typing still works


def test_flooding_worker_is_told_once_then_ignored():
    bot, ch, limits = make_bot(), FakeChannel(), Limits(Clock())
    bot.memory.set_language(RIDER, "Hindi")
    for i in range(25):
        respond(bot, ch, Incoming(message_id=str(i), sender=RIDER, kind="text", text="help"), limits=limits)
    assert len(ch.texts) == 21  # 20 replies, then one "please wait" and silence
    assert "एक मिनट" in ch.texts[-1][1]


def test_api_rate_limit_per_address(monkeypatch):
    monkeypatch.setattr(main.api_limits, "requests", RateLimiter(3, 60))
    client = TestClient(main.app)
    codes = [client.get("/api/me").status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]
    assert client.get("/health").status_code == 200  # only /api is limited


def test_wrong_link_tokens_lock_the_address_out():
    client = TestClient(main.app)
    codes = [client.get("/api/shift/me", headers={"Authorization": f"Bearer guess{i}"}).status_code for i in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]


# --- Bad input ------------------------------------------------------------------------------------

def test_huge_file_is_refused_with_a_reason():
    bot, ch = make_bot(), FakeChannel(media=(b"x" * (channel.MAX_MEDIA["image"] + 1), "image/jpeg"))
    assert respond(bot, ch, Incoming(message_id="1", sender=RIDER, kind="image", media_id="M")) is None
    assert "too big" in ch.texts[0][1]
    assert bot.memory.pending(RIDER) is None


def test_whatsapp_refuses_a_huge_file_before_downloading():
    import httpx

    from paycheck.whatsapp import WhatsApp
    calls = []

    def graph(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={"url": "https://cdn/file", "file_size": 50_000_000})

    wa = WhatsApp(token="t", phone_number_id="p", http=httpx.Client(transport=httpx.MockTransport(graph)))
    with pytest.raises(channel.TooBig):
        wa.fetch_media("M")
    assert len(calls) == 1  # never fetched the file itself


def test_a_very_long_message_is_cut_before_routing():
    bot, ch = make_bot(), FakeChannel()
    seen = []
    handle = bot.handle
    bot.handle = lambda m: seen.append(m) or handle(m)
    respond(bot, ch, Incoming(message_id="1", sender=RIDER, kind="text", text="a" * 100_000))
    assert len(seen[0].text) == channel.MAX_TEXT


def test_webhook_body_that_isnt_json_is_a_400(server):  # noqa: F811
    client, _, ch = server
    from test_whatsapp import sign
    body = b"not json"
    r = client.post("/whatsapp", content=body, headers={"content-type": "application/json",
                                                        "x-hub-signature-256": sign(body)})
    assert r.status_code == 400 and ch.texts == []


def test_one_malformed_message_doesnt_drop_the_others():
    payload = webhook({"from": RIDER, "id": "bad", "type": "image", "image": {}}, text_msg("YES", id="good"))
    assert [m.message_id for m in parse_webhook(payload)] == ["good"]


def test_malformed_message_is_acknowledged_so_meta_stops_resending(server):  # noqa: F811
    client, _, ch = server
    assert post(client, webhook({"from": RIDER, "id": "bad", "type": "text"})).status_code == 200


# --- Workers side by side -------------------------------------------------------------------------

def test_a_slow_screenshot_doesnt_hold_up_another_worker():
    started, release = threading.Event(), threading.Event()
    bot, ch = make_bot(), FakeChannel()
    read = bot.read_screen

    def slow(image, mime):
        started.set()
        release.wait(5)
        return read(image, mime)

    bot.read_screen = slow
    slow_one = threading.Thread(target=respond, args=(bot, ch, Incoming(
        message_id="1", sender=RIDER, kind="image", media_id="M")), kwargs={"voice": lambda *a: None})
    slow_one.start()
    assert started.wait(5)
    t0 = time.monotonic()
    respond(bot, ch, Incoming(message_id="2", sender="other", kind="text", text="help"))
    assert time.monotonic() - t0 < 2  # answered while the first read is still running
    assert ch.texts[-1][0] == "other"
    release.set()
    slow_one.join(5)
    assert "Is this correct?" in ch.texts[-1][1]


def test_one_memory_is_safe_to_share_between_threads(tmp_path):
    memory = Memory(tmp_path / "m.db")
    errors = []

    def work(n):
        try:
            for i in range(30):
                memory.set_language(f"w{n}", "Hindi" if i % 2 else "Kannada")
                memory.new_page_link(f"w{n}")
                memory.language(f"w{n}")
        except Exception as e:  # pragma: no cover - the failure we're testing for
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert {memory.language(f"w{n}") for n in range(8)} == {"Hindi"}


def test_filter_keeps_uvicorns_access_log_arguments_a_tuple():
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                               ("127.0.0.1:5", "GET", "/api/x?phone=9876543210", "1.1", 200), None)
    RedactingFilter().filter(record)
    assert isinstance(record.args, tuple) and record.args[4] == 200
    assert "9876543210" not in record.getMessage()
