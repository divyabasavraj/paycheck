import math
from decimal import ROUND_DOWN, Decimal

from paycheck.gps import Event, Point, clean, leg, metres, path, shifts, trips

START = 1_790_000_000_000  # ms; a fixed time so the tests don't depend on today
LAT, LON = 12.9716, 77.5946  # Bengaluru
M_PER_DEG = 6_371_000 * math.pi / 180


def north(m: float, t_s: float, accuracy: float = 5) -> Point:
    """A fix `m` metres north of the start, `t_s` seconds in."""
    return Point(t=START + int(t_s * 1000), lat=LAT + m / M_PER_DEG, lon=LON, accuracy=accuracy)


def ride(km: float, start_s: float, speed_kmh: float = 20, every_s: float = 5) -> list[Point]:
    """Fixes every few seconds along a straight `km` ride north."""
    seconds = km / speed_kmh * 3600
    n = int(seconds // every_s)
    return [north(km * 1000 * i / n, start_s + seconds * i / n) for i in range(n + 1)]


def tap(kind, s, trip="o1", **extra) -> Event:
    return Event(id=f"{trip}-{kind}-{s}", kind=kind, t=START + int(s * 1000), trip_id=trip, **extra)


# --- Distance ---------------------------------------------------------------------------------

def test_metres_matches_a_known_distance():
    assert abs(metres(north(0, 0), north(1000, 60)) - 1000) < 0.5
    # one degree of longitude on the equator is 111.19 km
    assert abs(metres(Point(t=0, lat=0, lon=77), Point(t=0, lat=0, lon=78)) - 111_195) < 1


def test_a_clean_ride_measures_its_length_and_never_more():
    km, hole = path(clean(ride(3.0, 0)))
    assert 2990 < km <= 3000.5 and not hole


def test_inaccurate_fixes_are_dropped():
    points = [north(0, 0), north(300, 300, accuracy=400), north(100, 20)]
    assert [p.t for p in clean(points)] == [points[0].t, points[2].t]


def test_a_jump_faster_than_a_bike_is_dropped():
    points = [north(0, 0), north(5000, 10), north(60, 15)]  # 5 km in 10 s
    assert len(clean(points)) == 2


def test_standing_still_adds_no_distance():
    # GPS wanders a few metres around a rider waiting at a restaurant for 10 minutes
    jitter = [north(5 * (-1) ** i, i * 10) for i in range(60)]
    assert path(clean(jitter)) == (0.0, False)


def test_a_hole_in_the_track_is_bridged_short_and_flagged():
    gapped = [p for p in ride(2, 0) if not 120_000 < p.t - START < 240_000]  # phone asleep for 2 min mid-ride
    m, hole = path(clean(gapped))
    assert hole and m <= 2000.5


def test_out_of_order_fixes_are_sorted_first():
    points = ride(1, 0)
    assert path(clean(points[::-1])) == path(clean(points))


# --- Legs ---------------------------------------------------------------------------------------

def test_leg_rounds_down_and_is_complete_when_tracked_throughout():
    points = clean(ride(2.5, 0))
    result = leg(points, START, points[-1].t)
    assert result.complete and result.km <= Decimal("2.50") and result.km >= Decimal("2.48")


def test_leg_starts_from_the_fix_just_before_the_tap():
    points = clean(ride(1, 0))
    tapped = points[3].t - 1  # tapped 'accepted' a moment before the fourth fix
    with_anchor = leg(points, tapped, points[-1].t)
    m, _ = path(points[2:])  # measured from the third fix, the last one before the tap
    assert with_anchor.km == (Decimal(m) / 1000).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def test_leg_with_no_fixes_says_nothing():
    result = leg([], START, START + 600_000)
    assert result.km is None and not result.complete


def test_leg_that_lost_gps_before_the_end_is_incomplete():
    points = clean(ride(1, 0))  # 180 s of riding
    result = leg(points, START, START + 900_000)  # but delivered tapped at 900 s
    assert not result.complete


# --- Trips and shifts ---------------------------------------------------------------------------

def test_one_order_gives_pickup_km_drop_km_and_wait():
    to_restaurant = ride(1.2, 0)  # 216 s
    waiting = [north(1200 + 3 * (-1) ** i, 216 + 10 * i) for i in range(1, 70)]  # ~11.5 min stood still
    drop = [north(1200 + (p.lat - LAT) * M_PER_DEG, (p.t - START) / 1000 + 916) for p in ride(3.4, 0)]
    events = [tap("accepted", 0, platform="swiggy", order_ref="123"), tap("at_pickup", 216),
              tap("picked_up", 916), tap("delivered", (drop[-1].t - START) / 1000)]
    [trip] = trips(events, to_restaurant + waiting + drop)
    assert trip.status == "delivered" and trip.platform == "swiggy" and trip.order_ref == "123"
    assert Decimal("1.18") <= trip.pickup.km <= Decimal("1.20") and trip.pickup.complete
    assert Decimal("3.38") <= trip.drop.km <= Decimal("3.40") and trip.drop.complete
    assert trip.wait_minutes == 11  # 700 s rounds down
    assert trip.accepted_at.utcoffset().total_seconds() == 5.5 * 3600  # shown in Indian time


def test_an_order_still_in_progress_and_a_cancelled_one():
    events = [tap("accepted", 0, trip="a", platform="zomato"), tap("at_pickup", 300, trip="a"),
              tap("accepted", 400, trip="b", platform="blinkit"), tap("cancelled", 500, trip="b")]
    a, b = trips(events, [])
    assert (a.trip_id, a.status, a.pickup.km, a.drop) == ("a", "open", None, None)
    assert (b.trip_id, b.status) == ("b", "cancelled")


def test_a_stage_tapped_twice_keeps_the_last_tap():
    events = [tap("accepted", 0), tap("at_pickup", 60), tap("at_pickup", 120), tap("picked_up", 420)]
    [trip] = trips(events, [])
    assert trip.wait_minutes == 5


def test_trips_are_grouped_into_shifts():
    events = [Event(id="s1", kind="shift_start", t=START), tap("accepted", 10, trip="a"),
              Event(id="e1", kind="shift_end", t=START + 3_600_000),
              Event(id="s2", kind="shift_start", t=START + 7_200_000), tap("accepted", 7300, trip="b")]
    first, second = shifts(events, [])
    assert [t.trip_id for t in first.trips] == ["a"] and first.ended_at is not None
    assert [t.trip_id for t in second.trips] == ["b"] and second.ended_at is None  # still on shift


def test_a_shift_started_twice_closes_the_first():
    events = [Event(id="s1", kind="shift_start", t=START), Event(id="s2", kind="shift_start", t=START + 60_000)]
    first, second = shifts(events, [])
    assert first.ended_at == second.started_at
