"""Day 13: an order screen checked against the worker's own GPS log of that order."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from paycheck.auditor import FindingKind, audit_order, load_rate_cards, match_trip
from paycheck.evidence import EvidenceResult, ScreenType
from paycheck.explainer import explain
from paycheck.gps import Event, Leg, Point, Trip
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator
from paycheck.schemas import IST, Order, Platform

CARDS = load_rate_cards()  # Swiggy: ₹5/km pickup and drop, ₹1/min after 10 free. Zomato: ₹5/km drop, ₹20 over 8 km
DONE = datetime(2026, 9, 19, 13, 0, tzinfo=IST)


def order(**overrides) -> Order:
    fields = dict(order_id="SWG-1", platform=Platform.SWIGGY, completed_at=DONE,
                  pickup_distance_km=Decimal("1"), drop_distance_km=Decimal("3"), wait_minutes=5,
                  base_pay=Decimal("25"), distance_pay=Decimal("20"))
    fields.update(overrides)
    return Order(**fields)


def trip(pickup="1.2", drop="4.8", wait=5, complete=True, ref=None, platform=Platform.SWIGGY,
         delivered=DONE, status="delivered", trip_id="t1") -> Trip:
    def leg_(km):
        return Leg(km=Decimal(km), points=40, complete=complete) if km is not None else None
    return Trip(trip_id=trip_id, platform=platform, order_ref=ref, status=status,
                accepted_at=delivered - timedelta(minutes=30), delivered_at=delivered,
                pickup=leg_(pickup), drop=leg_(drop), wait_minutes=wait)


def kinds(report) -> dict[FindingKind, Decimal]:
    return {f.kind: f.amount for f in report.findings}


# --- Which logged trip is this order? -------------------------------------------------------

def test_the_order_number_matches_even_hours_apart():
    far = trip(ref="#swg-1 ", delivered=DONE + timedelta(hours=3))
    assert match_trip(order(), [trip(trip_id="other"), far]) is far


def test_time_matches_only_when_exactly_one_trip_fits():
    near = trip(delivered=DONE + timedelta(minutes=3))
    assert match_trip(order(), [near]) is near
    assert match_trip(order(), [near, trip(trip_id="t2", delivered=DONE - timedelta(minutes=2))]) is None  # which one?
    assert match_trip(order(), [trip(delivered=DONE + timedelta(minutes=9))]) is None


@pytest.mark.parametrize("other", [
    trip(ref="SWG-2"),  # the worker typed a different order number
    trip(platform=Platform.ZOMATO),
    trip(status="open"),
    trip(status="cancelled"),
])
def test_never_matches_another_order(other):
    assert match_trip(order(), [other]) is None


# --- km ---------------------------------------------------------------------------------------

def test_more_km_ridden_than_paid_is_owed():
    # screen: 1 + 3 km, paid ₹20 (right for 4 km). Phone: 1.2 + 4.8 = 6 km → ₹30, so ₹10 short.
    report = audit_order(order(), CARDS, trip())
    assert kinds(report) == {FindingKind.KM_UNDERCOUNTED: Decimal("10.00")}
    f = report.findings[0]
    assert "6.0 km" in f.detail and "4 km" in f.detail and f.route == "advocate"


def test_a_small_gap_is_a_route_difference_not_a_claim():
    report = audit_order(order(), CARDS, trip(pickup="1.1", drop="3.3"))  # 4.4 km: within 0.5 km
    assert report.findings == []
    assert any("agree" in n for n in report.notes)


def test_a_leg_with_gaps_is_not_evidence():
    report = audit_order(order(), CARDS, trip(complete=False))
    assert report.findings == []
    assert any("gaps" in n for n in report.notes)


def test_the_screen_shortfall_and_the_gps_shortfall_are_not_counted_twice():
    # paid ₹15 for a screen 4 km (₹20 due) → ₹5. Phone 6 km (₹30 due) → ₹10 more. Together ₹15 = ₹30 − ₹15.
    report = audit_order(order(distance_pay=Decimal("15")), CARDS, trip())
    assert kinds(report) == {FindingKind.DISTANCE_UNDERPAID: Decimal("5.00"),
                             FindingKind.KM_UNDERCOUNTED: Decimal("10.00")}
    assert report.total_owed == Decimal("15.00")


def test_drop_only_card_and_long_distance_pay_from_gps():
    # Zomato pays drop km only. Screen 7.5 km, ₹37.50 paid. Phone 8.6 km: ₹43 + ₹20 return pay = ₹63.
    o = order(order_id="ZMT-9", platform=Platform.ZOMATO, pickup_distance_km=None,
              drop_distance_km=Decimal("7.5"), distance_pay=Decimal("37.50"), base_pay=Decimal("20"))
    report = audit_order(o, CARDS, trip(pickup=None, drop="8.6", platform=Platform.ZOMATO))
    assert kinds(report) == {FindingKind.KM_UNDERCOUNTED: Decimal("25.50")}
    assert "return pay" in report.findings[0].detail


def test_a_screen_without_km_is_checked_against_the_phone():
    report = audit_order(order(pickup_distance_km=None, drop_distance_km=None, distance_pay=Decimal("0")),
                         CARDS, trip())
    assert kinds(report) == {FindingKind.KM_UNDERCOUNTED: Decimal("30.00")}
    assert "shows no km" in report.findings[0].detail


# --- Waiting --------------------------------------------------------------------------------

def test_a_longer_wait_than_paid_is_owed():
    # screen 5 min (nothing due). Phone 18 min: 8 min beyond the free 10 → ₹8.
    report = audit_order(order(), CARDS, trip(pickup="1", drop="3", wait=18))
    assert kinds(report) == {FindingKind.WAIT_UNDERCOUNTED: Decimal("8")}
    assert "18 min" in report.findings[0].detail


def test_a_minute_off_is_tapping_noise():
    report = audit_order(order(wait_minutes=11, wait_pay=Decimal("1")), CARDS, trip(pickup="1", drop="3", wait=12))
    assert report.findings == []


def test_wait_shortfall_on_screen_and_on_gps_not_counted_twice():
    # screen: 15 min, ₹0 paid → ₹5 (WAIT_UNPAID). Phone: 20 min → ₹10 due, ₹5 more.
    report = audit_order(order(wait_minutes=15), CARDS, trip(pickup="1", drop="3", wait=20))
    assert kinds(report) == {FindingKind.WAIT_UNPAID: Decimal("5"), FindingKind.WAIT_UNDERCOUNTED: Decimal("5")}


def test_no_trip_means_the_old_audit():
    assert audit_order(order(), CARDS) == audit_order(order(), CARDS, None)


# --- Through the bot: logged trip → order screenshot → YES → audit uses the GPS ----------------

def test_the_bot_checks_an_order_against_the_logged_trip():
    memory = Memory(":memory:")
    t0 = int(DONE.timestamp() * 1000) - 1_200_000  # accepted 20 min before the screen's time
    step = 1 / 111.195 / 20  # degrees per fix: 20 fixes per km north
    pickup = [Point(t=t0 + i * 10_000, lat=12.97 + i * step, lon=77.59, accuracy=8) for i in range(21)]  # 1 km
    drop = [Point(t=t0 + 600_000 + i * 10_000, lat=12.97 + (20 + i) * step, lon=77.59, accuracy=8)
            for i in range(61)]  # 3 km
    taps = [Event(id="a", kind="accepted", t=t0, trip_id="o1", platform=Platform.SWIGGY, order_ref="SWG-1"),
            Event(id="b", kind="at_pickup", t=t0 + 200_000, trip_id="o1"),
            Event(id="c", kind="picked_up", t=t0 + 600_000, trip_id="o1"),  # waited 6 min 40 s
            Event(id="d", kind="delivered", t=t0 + 1_200_000, trip_id="o1")]
    memory.save_track("w1", pickup + drop, taps)

    # The screen says 1 + 1.5 km and paid ₹12.50 for it: right for 2.5 km, short for the 4 km ridden.
    screen = order(drop_distance_km=Decimal("1.5"), distance_pay=Decimal("12.50"))
    chat = Orchestrator(memory, read_screen=lambda image, mime: EvidenceResult(screen_type=ScreenType.ORDER, order=screen),
                        explain=lambda report, language: explain(report, model="", language=language))
    chat.handle(Message(worker_id="w1", image=b"png"))
    chat.handle(Message(worker_id="w1", text="yes"))

    report = memory.audits("w1")[-1].report
    assert [f.kind for f in report.findings] == [FindingKind.KM_UNDERCOUNTED]
    assert Decimal("7") <= report.total_owed <= Decimal("7.50")  # 3.9x km × ₹5 − ₹12.50, GPS erring low
    assert memory.orders("w1") == [screen]  # kept for the Coach
