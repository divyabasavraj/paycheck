import time

import pytest
from fastapi.testclient import TestClient

from paycheck import main, shift
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator, detect_intent


@pytest.fixture
def memory():
    return Memory(":memory:")


@pytest.fixture
def client(memory):
    main.app.dependency_overrides[shift.get_store] = lambda: memory
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def now_ms():
    return int(time.time() * 1000)


def one_order(t0):
    """Shift on, one order ridden 0.5 km north to the restaurant, 4 minutes' wait, 1 km on."""
    step = 0.5 / 111.195 / 10  # degrees of latitude per fix
    points = [{"t": t0 + i * 10_000, "lat": 12.97 + i * step, "lon": 77.59, "accuracy": 8} for i in range(11)]
    points += [{"t": t0 + 340_000 + i * 10_000, "lat": 12.97 + (10 + 2 * i) * step, "lon": 77.59, "accuracy": 8}
               for i in range(11)]
    events = [{"id": "s", "kind": "shift_start", "t": t0 - 1000},
              {"id": "a", "kind": "accepted", "t": t0, "trip_id": "o1", "platform": "swiggy", "order_ref": "SW-1"},
              {"id": "b", "kind": "at_pickup", "t": t0 + 100_000, "trip_id": "o1"},
              {"id": "c", "kind": "picked_up", "t": t0 + 340_000, "trip_id": "o1"},
              {"id": "d", "kind": "delivered", "t": t0 + 440_000, "trip_id": "o1"}]
    return {"points": points, "events": events}


# --- The link --------------------------------------------------------------------------------

def test_the_page_and_its_files_are_served(client):
    assert "PayCheck" in client.get("/shift/").text
    for path, kind in [("app.js", "javascript"), ("sw.js", "javascript"), ("manifest.webmanifest", ""),
                       ("icon.svg", "svg")]:
        response = client.get(f"/shift/{path}")
        assert response.status_code == 200 and kind in response.headers["content-type"]


def test_no_token_or_a_wrong_one_opens_nothing(client, memory):
    memory.new_shift_link("w1")
    assert client.get("/api/shift/me").status_code == 401
    assert client.get("/api/shift/me", headers=auth("guess")).status_code == 401


def test_a_new_link_turns_the_old_one_off(client, memory):
    old = memory.new_shift_link("w1")
    new = memory.new_shift_link("w1")
    assert client.get("/api/shift/me", headers=auth(old)).status_code == 401
    assert client.get("/api/shift/me", headers=auth(new)).status_code == 200


def test_only_the_hash_of_the_secret_is_stored(memory):
    token = memory.new_shift_link("w1")
    stored = memory.db.execute("SELECT token_hash FROM shift_links").fetchone()[0]
    assert token not in stored and len(stored) == 64


# --- Consent comes first ----------------------------------------------------------------------

def test_nothing_is_saved_before_consent(client, memory):
    token = memory.new_shift_link("w1")
    assert client.get("/api/shift/me", headers=auth(token)).json()["consented"] is False
    response = client.post("/api/shift/sync", json=one_order(now_ms()), headers=auth(token))
    assert response.status_code == 403
    assert memory.track("w1") == ([], [])


def test_consent_to_an_old_text_is_refused(client, memory):
    token = memory.new_shift_link("w1")
    assert client.post("/api/shift/consent", json={"version": 0}, headers=auth(token)).status_code == 409


def test_the_page_speaks_the_workers_language(client, memory):
    memory.set_language("w1", "Kannada")
    token = memory.new_shift_link("w1")
    assert client.get("/api/shift/me", headers=auth(token)).json()["language"] == "kn"


# --- Logging trips ----------------------------------------------------------------------------

def consented(client, memory, worker="w1"):
    token = memory.new_shift_link(worker)
    version = client.get("/api/shift/me", headers=auth(token)).json()["consent_version"]
    assert client.post("/api/shift/consent", json={"version": version}, headers=auth(token)).status_code == 200
    return token


def test_a_logged_order_comes_back_with_km_and_wait(client, memory):
    token = consented(client, memory)
    assert client.post("/api/shift/sync", json=one_order(now_ms() - 600_000), headers=auth(token)).json() == \
        {"points": 22, "events": 5}
    [today] = client.get("/api/shift/shifts?days=2", headers=auth(token)).json()
    [trip] = today["trips"]
    assert trip["platform"] == "swiggy" and trip["order_ref"] == "SW-1" and trip["status"] == "delivered"
    assert 0.48 <= float(trip["pickup"]["km"]) <= 0.50
    assert 0.98 <= float(trip["drop"]["km"]) <= 1.00
    assert trip["wait_minutes"] == 4


def test_a_batch_sent_twice_is_stored_once(client, memory):
    token = consented(client, memory)
    batch = one_order(now_ms() - 600_000)
    client.post("/api/shift/sync", json=batch, headers=auth(token))
    client.post("/api/shift/sync", json=batch, headers=auth(token))
    events, points = memory.track("w1")
    assert (len(events), len(points)) == (5, 22)


def test_riders_never_see_each_others_trips(client, memory):
    first = consented(client, memory, "w1")
    second = consented(client, memory, "w2")
    client.post("/api/shift/sync", json=one_order(now_ms() - 600_000), headers=auth(first))
    assert client.get("/api/shift/shifts?days=2", headers=auth(second)).json() == []


def test_bad_points_are_refused_whole(client, memory):
    token = consented(client, memory)
    batch = {"points": [{"t": now_ms(), "lat": 200, "lon": 77.59}]}
    assert client.post("/api/shift/sync", json=batch, headers=auth(token)).status_code == 422
    assert memory.track("w1") == ([], [])


def test_withdrawing_deletes_everything_and_stops_saving(client, memory):
    token = consented(client, memory)
    client.post("/api/shift/sync", json=one_order(now_ms() - 600_000), headers=auth(token))
    assert client.delete("/api/shift/data", headers=auth(token)).json() == {"status": "deleted"}
    assert memory.track("w1") == ([], [])
    assert client.get("/api/shift/me", headers=auth(token)).json()["consented"] is False
    assert client.post("/api/shift/sync", json=one_order(now_ms()), headers=auth(token)).status_code == 403


# --- The bot hands out the link ---------------------------------------------------------------

@pytest.mark.parametrize("body", ["TRIPS", "gps", "shift link please", "ट्रिप", "শিফট", "ಟ್ರಿಪ್"])
def test_trips_keywords(body):
    assert detect_intent(body) == "trips"


def test_trips_sends_a_working_private_link(client, memory, monkeypatch):
    monkeypatch.setattr("paycheck.orchestrator.settings.public_url", "https://example.trycloudflare.com/")
    reply = Orchestrator(memory).handle(Message(worker_id="w1", text="TRIPS"))
    link = next(line for line in reply.text.splitlines() if line.startswith("https://"))
    assert link.startswith("https://example.trycloudflare.com/shift/#t=")
    token = link.split("#t=")[1]
    assert client.get("/api/shift/me", headers=auth(token)).status_code == 200
    assert reply.speech is None or token not in reply.speech


def test_trips_reply_is_in_the_workers_language_and_never_reads_the_secret_aloud(memory):
    memory.set_language("w1", "Hindi")
    bot = Orchestrator(memory, hear=lambda audio, mime, language: type("T", (), {"text": "ट्रिप"})())
    reply = bot.handle(Message(worker_id="w1", audio=b"ogg"))
    assert "निजी शिफ़्ट लिंक" in reply.text and "#t=" in reply.text
    assert "#t=" not in reply.speech and "http" not in reply.speech
