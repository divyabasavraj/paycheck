"""A simulated city of delivery riders, to build and test Collective Insights before real riders join.

Collective Insights needs many riders: one rider's audits can't show a pattern. Real data from
200 riders doesn't exist yet, so this makes it, in Bengaluru, for twelve weeks (6 Jul – 27 Sep 2026):
- riders live in an area, pick up mostly there, work 4–6 days a week in lunch and/or dinner
  shifts, on one or two apps; three in four use the shift logger;
- every order is paid by the platform's rate card (data/rate_cards.json, including Blinkit's
  1 Sep cut from ₹25 to ₹15 minimum), with surge and tips on top;
- a few platforms underpay in specific, hidden ways (PLANTED below). Each is recorded as ground
  truth, so tests can check that the real Auditor and the Collective find exactly these, and
  nothing that wasn't planted.

Nothing here is the Auditor's job. Every simulated order goes through the real `audit_order`,
with the trip the rider's phone would have logged, exactly as a worker's confirmed screenshot
does. What comes out is the pool the Collective reads, plus the truth to grade it against.

Seeded, so the same seed gives the same city every time.
"""

import hashlib
import math
import random
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal

from pydantic import BaseModel

from paycheck.auditor import _cards_for, audit_order, load_rate_cards
from paycheck.coach import Span, Zone, load_zones, slot_of
from paycheck.collective import Contribution, contribution
from paycheck.gps import Leg, Point, Trip
from paycheck.schemas import IST, Order, Platform, RateCard

START = date(2026, 7, 6)  # a Monday
WEEKS = 12
SPEED_KMH = 20
# Busy delivery hubs get more riders. Areas not listed weigh 1.
ZONE_WEIGHT = {"Koramangala": 4, "HSR Layout": 4, "Whitefield": 4, "Marathahalli": 3, "Indiranagar": 2,
               "BTM Layout": 2, "Bellandur": 2}
PLATFORM_WEIGHT = {Platform.SWIGGY: 35, Platform.ZOMATO: 30, Platform.BLINKIT: 13, Platform.ZEPTO: 12,
                   Platform.INSTAMART: 10}
QUICK = {Platform.BLINKIT, Platform.ZEPTO, Platform.INSTAMART}  # dark stores: short rides, no restaurant wait
GPS_SHARE = 0.75
SHIFTS = {"lunch": (11, 4), "dinner": (18, 5), "morning": (7, 4), "afternoon": (15, 3)}  # start hour, hours


class Planted(BaseModel):
    """One hidden way a platform underpays, and how much it really took."""

    name: str
    platform: Platform
    kind: str  # the FindingKind the Auditor should raise
    zones: list[str] | None  # None: every area
    since: date | None  # None: the whole period
    share: float  # of eligible orders
    orders: int = 0  # orders it actually hit
    riders: int = 0
    taken: Decimal = Decimal("0")  # what the riders really lost

    def applies(self, platform: Platform, zone: str, day: date) -> bool:
        return (platform == self.platform and (self.zones is None or zone in self.zones)
                and (self.since is None or day >= self.since))


def planted() -> list[Planted]:
    return [
        # Waiting beyond 10 free minutes is paid, so the app stops counting at 10. The screen
        # adds up, so only the rider's own log shows it.
        Planted(name="Swiggy caps the wait at 10 min", platform=Platform.SWIGGY, kind="wait_undercounted",
                zones=["Koramangala", "HSR Layout"], since=date(2026, 8, 17), share=0.8),
        # A map that routes as the crow flies across the lakes and flyovers: about a third short.
        Planted(name="Zomato's map undercounts km", platform=Platform.ZOMATO, kind="km_undercounted",
                zones=["Whitefield", "Marathahalli"], since=None, share=0.5),
        # Visible on the screen itself: base pay ₹15 where the card says ₹20.
        Planted(name="Zepto pays below its minimum", platform=Platform.ZEPTO, kind="below_minimum_pay",
                zones=None, since=date(2026, 9, 7), share=0.3),
        # Background noise: an odd order where shown waiting time goes unpaid. Too rare to be a pattern.
        Planted(name="Odd unpaid wait", platform=Platform.SWIGGY, kind="wait_unpaid", zones=None, since=None, share=0.02),
    ]


class Rider(BaseModel):
    worker_id: str
    zone: str
    platforms: list[Platform]
    days_per_week: int
    shifts: list[str]
    gps: bool


class Simulation(BaseModel):
    riders: list[Rider]
    pool: list[Contribution]
    planted: list[Planted]
    orders: int


def pseudonym(worker_id: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{worker_id}".encode()).hexdigest()[:16]


def simulate(riders: int = 200, seed: int = 16, weeks: int = WEEKS, cards: list[RateCard] | None = None,
             salt: str = "simulation") -> Simulation:
    rng = random.Random(seed)
    cards = load_rate_cards() if cards is None else cards
    zones, _ = load_zones()
    near = _neighbours(zones)
    issues = planted()
    hit_riders: dict[str, set[str]] = {p.name: set() for p in issues}
    people = [_rider(rng, i, zones) for i in range(1, riders + 1)]
    pool: list[Contribution] = []
    orders = 0
    for r in people:
        rider = pseudonym(r.worker_id, salt)
        for day in _work_days(rng, r, weeks):
            for shift in r.shifts:
                platform = rng.choice(r.platforms)
                start_hour, hours = SHIFTS[shift]
                t = datetime(day.year, day.month, day.day, start_hour, tzinfo=IST) + timedelta(minutes=rng.randint(-30, 30))
                end = t + timedelta(hours=hours)
                while True:
                    idle = _idle(rng, t)
                    accepted = t + timedelta(minutes=idle)
                    if accepted >= end:
                        break
                    zone = r.zone if rng.random() < 0.8 else rng.choice(near[r.zone])
                    order, trip = _order(rng, r, platform, zone, accepted, cards, issues, hit_riders, zones, len(pool))
                    report = audit_order(order, cards, trip if r.gps else None)
                    span = None
                    if r.gps:
                        back_km = Decimal(str(round(rng.uniform(0, 1.0), 2)))  # riding back between orders
                        span = Span(trip=trip, order=order, seconds=int((trip.delivered_at - t).total_seconds()),
                                    km=back_km + _gps_km(trip), zone=zone, slot=slot_of(accepted))
                    pool.append(contribution(rider, report, order=order, span=span))
                    orders += 1
                    t = trip.delivered_at
    for p in issues:
        p.riders = len(hit_riders[p.name])
    return Simulation(riders=people, pool=pool, planted=issues, orders=orders)


def _rider(rng: random.Random, i: int, zones: list[Zone]) -> Rider:
    names = [z.name for z in zones]
    zone = rng.choices(names, weights=[ZONE_WEIGHT.get(n, 1) for n in names])[0]
    platforms = list(PLATFORM_WEIGHT)
    first = rng.choices(platforms, weights=list(PLATFORM_WEIGHT.values()))[0]
    mine = [first]
    if rng.random() < 0.3:  # about a third ride for two apps
        mine.append(rng.choice([p for p in platforms if p != first]))
    shifts = rng.choices([["lunch", "dinner"], ["dinner"], ["lunch"], ["morning", "afternoon"]], weights=[5, 3, 1, 1])[0]
    return Rider(worker_id=f"sim-{i:03d}", zone=zone, platforms=mine, days_per_week=rng.randint(4, 6),
                 shifts=shifts, gps=rng.random() < GPS_SHARE)


def _neighbours(zones: list[Zone]) -> dict[str, list[str]]:
    def far(a: Zone, b: Zone) -> float:
        return math.hypot(a.lat - b.lat, (a.lon - b.lon) * math.cos(math.radians(a.lat)))
    return {z.name: [o.name for o in sorted((o for o in zones if o is not z), key=lambda o: far(z, o))[:3]]
            for z in zones}


def _work_days(rng: random.Random, r: Rider, weeks: int) -> list[date]:
    days = []
    for w in range(weeks):
        monday = START + timedelta(weeks=w)
        days += sorted(monday + timedelta(days=d) for d in rng.sample(range(7), r.days_per_week))
    return days


def _idle(rng: random.Random, t: datetime) -> int:
    """Minutes until the next order: short at lunch and dinner peaks, long in between."""
    peak = 12 <= t.hour < 14 or 19 <= t.hour < 22
    return max(1, round(rng.expovariate(1 / (6 if peak else 15))))


def _km(x: float) -> Decimal:
    return Decimal(str(round(x, 1)))


def _order(rng: random.Random, r: Rider, platform: Platform, zone: str, accepted: datetime, cards: list[RateCard],
           issues: list[Planted], hit_riders: dict[str, set[str]], zones: list[Zone], n: int):
    """One order: what really happened (the trip) and what the screen shows (the order)."""
    quick = platform in QUICK
    pickup = _km(rng.uniform(0.2, 1.0) if quick else rng.uniform(0.5, 3.0))
    drop = _km(rng.uniform(0.8, 3.5) if quick else (rng.uniform(8, 11) if rng.random() < 0.08 else rng.uniform(1, 7)))
    peak = 12 <= accepted.hour < 14 or 19 <= accepted.hour < 22
    wait = rng.randint(1, 5) if quick else rng.randint(5, 22) if peak else rng.randint(3, 12)
    ride = lambda km: timedelta(minutes=float(km) * 60 / SPEED_KMH)
    at_pickup = accepted + ride(pickup)
    picked = at_pickup + timedelta(minutes=wait)
    delivered = picked + ride(drop)

    card, _ = _cards_for(cards, platform, accepted.date())
    shown = {"pickup": pickup, "drop": drop, "wait": wait, "base": card.min_per_order or Decimal("20"), "wait_paid": True}
    if quick:
        shown["base"] += (Decimal("2") * drop).quantize(Decimal("1"))  # extra per order the card doesn't spell out

    def paid() -> Decimal:
        distance, long_pay, wait_pay = _pay(card, shown["pickup"], shown["drop"], shown["wait"])
        return shown["base"] + distance + long_pay + (wait_pay if shown["wait_paid"] else 0)

    for p in issues:
        if not p.applies(platform, zone, accepted.date()) or rng.random() >= p.share:
            continue
        before = paid()
        if p.kind == "wait_undercounted" and wait > 12:
            shown["wait"] = 10
        elif p.kind == "km_undercounted" and drop >= Decimal("1.5"):
            shown["drop"] = (drop * Decimal("0.65")).quantize(Decimal("0.1"))
        elif p.kind == "below_minimum_pay":
            shown["base"] = Decimal("15")
        elif p.kind == "wait_unpaid" and wait > 12:
            shown["wait_paid"] = False
        if (taken := before - paid()) > 0:
            p.orders += 1
            p.taken += taken
            hit_riders[p.name].add(r.worker_id)

    distance_pay, long_pay, wait_pay = _pay(card, shown["pickup"], shown["drop"], shown["wait"])
    surge = Decimal(rng.choice([0, 10, 20])) if peak and rng.random() < 0.5 else Decimal("0")
    tip = Decimal(rng.choice([10, 20, 30])) if rng.random() < 0.1 else Decimal("0")
    order = Order(order_id=f"{platform.value[:3].upper()}-{n:06d}", platform=platform, completed_at=delivered,
                  pickup_distance_km=shown["pickup"] if platform == Platform.SWIGGY else None,
                  drop_distance_km=shown["drop"], wait_minutes=None if quick else shown["wait"],
                  base_pay=shown["base"], distance_pay=distance_pay + long_pay,
                  wait_pay=wait_pay if shown["wait_paid"] else Decimal("0"),
                  surge_pay=surge, tip=tip)
    centre = next(z for z in zones if z.name == zone)
    phone = lambda km: Leg(km=(km * Decimal("0.97")).quantize(Decimal("0.01"), rounding=ROUND_DOWN),
                           points=max(3, int(float(km) * 30)), complete=rng.random() > 0.05)
    trip = Trip(trip_id=order.order_id, platform=platform, order_ref=order.order_id, status="delivered",
                accepted_at=accepted, delivered_at=delivered, pickup=phone(pickup), drop=phone(drop),
                wait_minutes=None if quick else wait,
                restaurant=Point(t=0, lat=centre.lat + rng.uniform(-0.01, 0.01), lon=centre.lon + rng.uniform(-0.01, 0.01)))
    return order, trip


def _pay(card: RateCard, pickup: Decimal, drop: Decimal, wait: int) -> tuple[Decimal, Decimal, Decimal]:
    """Distance pay, long-distance pay and waiting pay by the card, for the km and minutes shown."""
    if card.per_km is None:
        return Decimal("0"), Decimal("0"), Decimal("0")
    km = drop if card.paid_km == "drop" else pickup + drop
    distance = (card.per_km * km).quantize(Decimal("0.01"))
    long_pay = (card.long_distance_pay if card.long_distance_km is not None and card.long_distance_pay is not None
                and drop > card.long_distance_km else Decimal("0"))
    wait_pay = (card.wait_pay_per_minute * max(wait - card.free_wait_minutes, 0)
                if card.wait_pay_per_minute is not None and card.free_wait_minutes is not None else Decimal("0"))
    return distance, long_pay, wait_pay


def _gps_km(trip: Trip) -> Decimal:
    return sum((leg.km for leg in (trip.pickup, trip.drop) if leg and leg.km is not None), Decimal("0"))
