"""Day 14: the Coach (net ₹/hour after fuel, by slot and area) and the social-security day counter."""

import math
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from paycheck.coach import (Bucket, CoachReport, Days, coach, coach_text, days_text, engagement_days, load_zones,
                            slot_of, year_start, zone_of)
from paycheck.explainer import explain
from paycheck.gps import Event, Point, Trip
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator
from paycheck.schemas import IST, Order, Platform

from test_languages import english_sentences

KORAMANGALA = (12.9352, 77.6245)
M_PER_DEG = 6_371_000 * math.pi / 180
FUEL = Decimal("2.50")


class Rider:
    """Builds a shift: a fix every 10 s, riding north at 12 km/h or standing still."""

    def __init__(self, start: datetime, at=KORAMANGALA):
        self.t = int(start.timestamp() * 1000)
        self.lat, self.lon = at
        self.points: list[Point] = []
        self.events = [Event(id="start", kind="shift_start", t=self.t)]
        self._fix()

    def _fix(self):
        self.points.append(Point(t=self.t, lat=self.lat, lon=self.lon, accuracy=5))

    def ride(self, km: float):
        for _ in range(round(km * 30)):  # 12 km/h = 1 km per 300 s = 30 fixes of 33 m
            self.t += 10_000
            self.lat += 1000 / 30 / M_PER_DEG
            self._fix()

    def wait(self, minutes: int):
        for _ in range(minutes * 6):
            self.t += 10_000
            self._fix()

    def new_shift(self, after_minutes: int):
        self.events.append(Event(id=f"end-{self.t}", kind="shift_end", t=self.t))
        self.t += after_minutes * 60_000
        self.events.append(Event(id=f"start-{self.t}", kind="shift_start", t=self.t))
        self._fix()

    def tap(self, kind: str, trip: str, **extra):
        self.events.append(Event(id=f"{trip}-{kind}", kind=kind, t=self.t, trip_id=trip, **extra))

    def order(self, trip: str, idle: int = 0, to_restaurant: float = 1, wait: int = 5, to_customer: float = 3,
              platform=Platform.SWIGGY):
        """Idle, accept, ride to the restaurant, wait, ride to the customer. Returns the delivery time."""
        self.wait(idle)
        self.tap("accepted", trip, platform=platform, order_ref=trip)
        self.ride(to_restaurant)
        self.tap("at_pickup", trip)
        self.wait(wait)
        self.tap("picked_up", trip)
        self.ride(to_customer)
        self.tap("delivered", trip)
        return datetime.fromtimestamp(self.t / 1000, IST)


def paid(trip: str, at: datetime, pay: str = "70", platform=Platform.SWIGGY) -> Order:
    return Order(order_id=trip, platform=platform, completed_at=at, base_pay=Decimal(pay))


LUNCH = datetime(2026, 9, 19, 12, 0, tzinfo=IST)


# --- ₹/hour after fuel ------------------------------------------------------------------------

def test_one_order_counts_the_wait_before_it_and_fuel_for_every_km():
    r = Rider(LUNCH)
    done = r.order("A", idle=10)  # 10 min idle + 5 + 5 + 15 min = 35 min, 4 km
    report = coach(r.events, r.points, [paid("A", done)], FUEL)
    t = report.total
    assert t.orders == 1 and t.seconds == 35 * 60
    assert Decimal("3.9") < t.km <= Decimal("4")  # erring low, as gps.py does
    assert t.fuel == (t.km * FUEL).quantize(Decimal("0.01"))
    # (₹70 − ~₹10 fuel) over 35 min ≈ ₹102.9/hour, rounded down
    assert t.per_hour == Decimal("102")


def test_an_order_without_a_screenshot_is_left_out_but_its_time_is_not_given_to_the_next():
    r = Rider(LUNCH)
    a = r.order("A")
    r.order("B", idle=30)  # no screenshot for B
    c = r.order("C", idle=2)
    report = coach(r.events, r.points, [paid("A", a), paid("C", c)], FUEL)
    assert report.unpaid == 1 and report.total.orders == 2
    # C counts from B's delivery (2 + 5 + 5 + 15 min), not from A's: B's 30 idle minutes aren't C's
    assert report.total.seconds == (25 + 27) * 60


def test_orders_are_grouped_by_time_of_day_and_area():
    r = Rider(LUNCH)
    a = r.order("A")
    r.new_shift(7 * 60)  # back for dinner: the hours off shift belong to no order
    b = r.order("B")
    report = coach(r.events, r.points, [paid("A", a), paid("B", b, pay="120")], FUEL)
    assert [s.name for s in report.by_slot] == ["lunch (11–3)", "dinner (7–11)"]
    assert report.by_slot[1].per_hour > report.by_slot[0].per_hour  # same ride, more pay
    assert [z.name for z in report.by_zone] == ["Indiranagar", "Koramangala"]  # B's restaurant: 5 km north, best ₹/hour


@pytest.mark.parametrize("hour, slot", [(5, "late night (11–6)"), (23, "late night (11–6)"), (0, "late night (11–6)"),
                                        (6, "morning (6–11)"), (14, "lunch (11–3)"), (15, "afternoon (3–7)"),
                                        (19, "dinner (7–11)")])
def test_slots(hour, slot):
    assert slot_of(datetime(2026, 9, 19, hour, 30, tzinfo=IST)) == slot


def test_zones():
    zones, radius = load_zones()
    assert zone_of(Point(t=0, lat=12.9360, lon=77.6250), zones, radius) == "Koramangala"
    assert zone_of(Point(t=0, lat=12.97, lon=77.75), zones, radius) == "Whitefield"
    assert zone_of(Point(t=0, lat=13.5, lon=77.6), zones, radius) == "elsewhere"
    assert zone_of(None, zones, radius) == "elsewhere"


def bucket(name, orders, per_hour):
    return Bucket(name=name, orders=orders, seconds=3600, pay=Decimal(per_hour))


def test_a_best_time_needs_two_slots_with_enough_orders():
    report = CoachReport(fuel_per_km=FUEL, total=bucket("total", 9, 100), unpaid=0, by_zone=[],
                         by_slot=[bucket("lunch (11–3)", 3, 90), bucket("dinner (7–11)", 5, 140),
                                  bucket("late night (11–6)", 1, 400)])  # one lucky order proves nothing
    assert report.best_slot.name == "dinner (7–11)"
    assert "Your best time so far: dinner (7–11)." in coach_text(report, 30)
    report.by_slot = report.by_slot[1:]
    assert report.best_slot is None


def test_a_loss_shows_as_a_loss():
    report = CoachReport(fuel_per_km=FUEL, total=Bucket(name="total", orders=1, seconds=3600, pay=Decimal("5"),
                                                        fuel=Decimal("12")), unpaid=0, by_slot=[], by_zone=[])
    assert "Overall: -₹7 an hour" in coach_text(report, 30)


def test_nothing_to_coach_says_what_to_send():
    empty = CoachReport(fuel_per_km=FUEL, total=Bucket(name="total"), unpaid=2, by_slot=[], by_zone=[])
    text = coach_text(empty, 30, "Hindi")
    assert "TRIPS" in text and "2 लॉग किए गए ऑर्डर" in text


# --- Social-security days ---------------------------------------------------------------------

def test_the_financial_year_starts_in_april():
    assert year_start(date(2026, 10, 5)) == date(2026, 4, 1)
    assert year_start(date(2026, 3, 31)) == date(2025, 4, 1)
    assert year_start(date(2026, 4, 1)) == date(2026, 4, 1)


def at(d: date, hour=13) -> datetime:
    return datetime(d.year, d.month, d.day, hour, tzinfo=IST)


def test_a_day_counts_once_per_app_and_once_for_each_app():
    d = date(2026, 9, 1)
    orders = [paid("A", at(d)), paid("B", at(d, 20)),  # two Swiggy orders, one day
              paid("Z", at(d), platform=Platform.ZOMATO),  # Zomato the same day: a second day
              paid("old", at(date(2026, 3, 30)))]  # last financial year
    trip = Trip(trip_id="t", platform=Platform.BLINKIT, order_ref=None, status="delivered", accepted_at=at(d),
                delivered_at=at(d + timedelta(days=1)), pickup=None, drop=None, wait_minutes=None)
    days = engagement_days(orders, [trip], date(2026, 10, 5))
    assert days.by_platform == {Platform.SWIGGY: 1, Platform.ZOMATO: 1, Platform.BLINKIT: 1}
    assert days.total == 3 and not days.qualifies


def test_90_with_one_app_or_120_across_apps_qualifies():
    since = date(2026, 4, 1)
    assert Days(since=since, by_platform={Platform.SWIGGY: 90}, one_app=90, all_apps=120).qualifies
    assert not Days(since=since, by_platform={Platform.SWIGGY: 89, Platform.ZOMATO: 30}, one_app=90, all_apps=120).qualifies
    assert Days(since=since, by_platform={Platform.SWIGGY: 60, Platform.ZOMATO: 60}, one_app=90, all_apps=120).qualifies


def test_days_text_counts_and_nudges_e_shram():
    days = Days(since=date(2026, 4, 1), by_platform={Platform.SWIGGY: 64, Platform.BLINKIT: 58}, one_app=90, all_apps=120)
    text = days_text(days)
    assert "• Swiggy: 64 of 90 days" in text and "• All apps together: 122 of 120 days" in text
    assert "enough days" in text and "eshram.gov.in" in text and "14434" in text
    one = days_text(Days(since=date(2026, 4, 1), by_platform={Platform.SWIGGY: 3}, one_app=90, all_apps=120))
    assert "All apps" not in one and "enough days" not in one


# --- Through the bot ----------------------------------------------------------------------------

@pytest.mark.parametrize("language", ["English", "Hindi", "Bengali", "Kannada"])
def test_the_bot_answers_earnings_and_days(language):
    memory = Memory(":memory:")
    memory.set_language("w1", language)
    r = Rider(datetime.now(IST) - timedelta(hours=3))
    done = [r.order("A"), r.order("B", idle=5), r.order("C", idle=5)]
    memory.save_track("w1", r.points, r.events)
    memory.save_orders("w1", [paid(t, d) for t, d in zip("ABC", done)][:2])  # C has no screenshot
    bot = Orchestrator(memory, explain=lambda report, lang: explain(report, model="", language=lang),
                       today=lambda: datetime.now(IST).date())

    earnings = bot.handle(Message(worker_id="w1", text="earnings"))
    days = bot.handle(Message(worker_id="w1", text="days"))
    assert earnings.agent == days.agent == "coach"
    assert "Koramangala" in earnings.text and "₹" in earnings.text
    assert "Swiggy" in days.text and "14434" in days.text
    assert english_sentences(earnings.text) == [] or language == "English"
    assert english_sentences(days.text) == [] or language == "English"
