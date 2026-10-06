"""Days 18–19: the dashboard's API: the worker's page, the collective view, the live agent steps."""

import asyncio
import json
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from paycheck import dashboard, main
from paycheck.collective import K_MIN
from paycheck.config import settings
from paycheck.explainer import explain
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator
from paycheck.simulate import simulate
from paycheck.trace import Tracer, tracer

from test_orchestrator import FakeReader, truth

TODAY = date(2026, 9, 23)  # the Swiggy mock's payout ended 21 Sep: the IDRC window is still open


@pytest.fixture
def memory(monkeypatch):
    m = Memory(":memory:")
    bot = Orchestrator(m, explain=lambda r, lang: explain(r, model="", language=lang), today=lambda: TODAY)
    monkeypatch.setattr(dashboard, "get_store", lambda: m)
    monkeypatch.setattr(dashboard, "get_bot", lambda: bot)
    monkeypatch.setattr(settings, "text_model", "")  # no model calls anywhere: explanations and drafts use templates
    return m


@pytest.fixture
def client():
    return TestClient(main.app)


def chat(memory, *messages, reader=None, worker="w1"):
    bot = Orchestrator(memory, read_screen=reader or FakeReader(), today=lambda: TODAY,
                       explain=lambda r, lang: explain(r, model="", language=lang))
    return [bot.handle(Message(worker_id=worker, text=m) if m != "IMAGE" else
                       Message(worker_id=worker, image=b"png")) for m in messages]


def link_token(text: str) -> str:
    return text.split("/me#t=")[1].split()[0]


# --- PAGE: the worker's private link ----------------------------------------------------------

def test_page_sends_a_private_link_that_only_its_hash_unlocks(memory):
    [reply] = chat(memory, "page")
    assert f"{settings.dashboard_url}/me#t=" in reply.text
    token = link_token(reply.text)
    assert memory.page_worker(token) == "w1"
    assert token not in str(memory.db.execute("SELECT * FROM page_links").fetchall())
    assert token not in (reply.speech or "")  # a secret read aloud helps nobody


def test_a_new_page_link_turns_off_the_old_one_but_not_the_shift_link(memory):
    shift = memory.new_shift_link("w1")
    old = link_token(chat(memory, "page")[0].text)
    new = link_token(chat(memory, "dashboard")[0].text)
    assert memory.page_worker(old) is None and memory.page_worker(new) == "w1"
    assert memory.shift_worker(shift) == "w1"
    assert memory.page_worker(shift) is None  # and a shift link never opens the page


def test_page_works_in_every_language(memory):
    for word, language in (("पेज", "Hindi"), ("পেজ", "Bengali"), ("ಪೇಜ್", "Kannada")):
        [reply] = chat(memory, word, worker=language)
        assert "/me#t=" in reply.text and reply.language == language


# --- /api/me ---------------------------------------------------------------------------------------

def test_the_page_needs_the_link(memory, client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_the_page_shows_checks_owed_and_complaint_dates_in_the_workers_language(memory, client):
    memory.set_language("w1", "Hindi")
    chat(memory, "IMAGE", "yes", "appeal", "send", reader=FakeReader(truth("swiggy_weekly_missing_bonus")))
    chat(memory, "IMAGE", "yes", reader=FakeReader(truth("blinkit_weekly_rate_cut")))
    token = link_token(chat(memory, "page")[0].text)

    page = client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert page["language"] == "hi" and Decimal(page["owed"]) == Decimal("600")
    assert Decimal(page["lost"]) > 0  # the Blinkit rate cut
    blinkit, swiggy = page["audits"]  # newest first
    assert blinkit["platform"] == "blinkit" and blinkit["complaint"] is None
    complaint = swiggy["complaint"]
    assert complaint["step"] == "in_app" and complaint["filed_on"] == "2026-09-23"
    assert [s[0] for s in complaint["ladder"]] == ["in_app", "idrc", "board"]
    assert all(not c["label"].isascii() for c in complaint["clocks"])  # Hindi labels
    assert "₹600" in complaint["text"]  # the complaint itself stays English
    assert swiggy["findings"][0]["kind"] == "incentive_unpaid"


def test_the_page_never_shows_another_workers_checks(memory, client):
    chat(memory, "IMAGE", "yes", reader=FakeReader(truth("swiggy_weekly_missing_bonus")), worker="w2")
    token = link_token(chat(memory, "page")[0].text)
    page = client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert page["audits"] == [] and Decimal(page["owed"]) == 0


# --- /api/collective -------------------------------------------------------------------------------

@pytest.fixture
def city_db(tmp_path, monkeypatch):
    path = tmp_path / "simulated.db"
    Memory(path).add_to_pool(simulate(riders=60, weeks=6).pool)
    monkeypatch.setattr(settings, "collective_db", str(path))
    dashboard._collective.clear()
    return path


def test_the_collective_view_is_public_and_anonymised(city_db, client):
    view = client.get("/api/collective").json()
    assert view["simulated"] is True and view["report"]["riders"] == 60
    assert "PayCheck collective evidence" in view["brief"]
    assert len(view["areas"]) == 17
    for area in view["areas"]:
        assert area["riders"] is None or area["riders"] >= K_MIN
        if area["riders"] is None:
            assert area["orders"] is None and area["per_hour"] is None
    assert "sim-0" not in json.dumps(view)


def test_the_collective_view_is_built_once_per_change_to_the_pool(city_db, client, monkeypatch):
    first = client.get("/api/collective").json()
    calls = []
    monkeypatch.setattr(dashboard, "insights", lambda *a: calls.append(a))
    assert client.get("/api/collective").json() == first and calls == []  # cached
    Memory(city_db).add_to_pool(simulate(riders=1, weeks=1, seed=99).pool)
    with pytest.raises(Exception):  # the pool changed, so it's rebuilt (here by the stub, which breaks)
        client.get("/api/collective")
    assert calls


# --- The operator: live steps and demo messages ------------------------------------------------------

def test_the_live_view_is_off_without_a_token_and_locked_with_one(client, monkeypatch):
    monkeypatch.setattr(settings, "dashboard_token", "")
    assert client.get("/api/live").status_code == 503
    monkeypatch.setattr(settings, "dashboard_token", "s3cret")
    assert client.get("/api/live").status_code == 401
    assert client.get("/api/live", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/live", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert client.post("/api/demo/message", json={"text": "help"}).status_code == 401


@pytest.fixture
def operator(monkeypatch):
    monkeypatch.setattr(settings, "dashboard_token", "s3cret")
    return {"Authorization": "Bearer s3cret"}


def test_a_demo_screenshot_shows_every_agent_step_in_order(memory, client, operator):
    after = tracer.since()[-1].id if tracer.since() else 0
    read = client.post("/api/demo/message", json={"screen": "swiggy_weekly_missing_bonus"}, headers=operator)
    assert read.status_code == 200 and "Is this correct?" in read.json()["text"]
    client.post("/api/demo/message", json={"text": "yes"}, headers=operator)

    steps = client.get(f"/api/live?after={after}", headers=operator).json()
    assert [s["agent"] for s in steps] == ["orchestrator", "evidence", "orchestrator",
                                           "orchestrator", "auditor", "collective", "explainer", "orchestrator"]
    assert len({s["run"] for s in steps}) == 2  # two messages
    auditor = next(s for s in steps if s["agent"] == "auditor")
    assert "₹600 owed" in auditor["text"] and auditor["data"]["findings"] == ["incentive_unpaid"]
    assert "template" in next(s for s in steps if s["agent"] == "explainer")["text"]
    assert "demo-rider" not in json.dumps(steps)  # a short salted tag, never the id
    assert memory.audits("demo-rider")  # demo messages are a separate, labelled worker


def test_demo_screens_are_the_mocks_and_unknown_ones_are_refused(memory, client, operator):
    names = [s["name"] for s in client.get("/api/demo/screens", headers=operator).json()]
    assert "swiggy_weekly_missing_bonus" in names and "swiggy_weekly_blurry" not in names  # no truth to stand in
    assert client.post("/api/demo/message", json={"screen": "../../etc/passwd"}, headers=operator).status_code == 404
    assert client.post("/api/demo/message", json={}, headers=operator).status_code == 422


def test_steps_outside_a_message_are_dropped_and_the_buffer_is_bounded():
    t = Tracer(size=3)
    t.step("auditor", "from a script")
    assert t.since() == []
    run = t.start("w1")
    for i in range(5):
        t.step("auditor", f"step {i}")
    t.end(run)
    assert [s.text for s in t.since()] == ["step 2", "step 3", "step 4"]
    assert [s.text for s in t.since(after=4)] == ["step 4"]


def test_the_stream_sends_each_step_once_as_a_server_sent_event():
    run = tracer.start("w1")
    tracer.step("coach", "streamed")
    tracer.end(run)
    after = tracer.since()[-2].id if len(tracer.since()) > 1 else 0

    class Request:
        checks = 0

        async def is_disconnected(self):
            self.checks += 1
            return self.checks > 2

    async def collect():
        return [chunk async for chunk in dashboard._stream(Request(), after, poll=0)]

    chunks = asyncio.run(collect())
    events = [json.loads(c.split("data: ")[1]) for c in chunks if c.startswith("id:")]
    assert events[-1]["text"] == "streamed" and len(events) == len({e["id"] for e in events})


def test_the_dashboard_origin_may_call_the_api(client):
    r = client.options("/api/me", headers={"Origin": settings.dashboard_url, "Access-Control-Request-Method": "GET",
                                           "Access-Control-Request-Headers": "authorization"})
    assert r.headers["access-control-allow-origin"] == settings.dashboard_url
    other = client.options("/api/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in other.headers
