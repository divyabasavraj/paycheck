"""Days 16–17: the simulated city, and Collective Insights finding what was planted in it."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from paycheck.auditor import FindingCategory, FindingKind, load_rate_cards
from paycheck.collective import (K_MIN, Contribution, Flag, brief, insights, onset, patterns, rate_impacts)
from paycheck.evidence import EvidenceResult, ScreenType
from paycheck.explainer import explain
from paycheck.memory import Memory
from paycheck.orchestrator import Message, Orchestrator
from paycheck.schemas import Order, Platform, RateCard
from paycheck.simulate import simulate

from test_coach import LUNCH, Rider, paid

FUEL = Decimal("2.50")
V = FindingCategory.RULE_VIOLATION
SWIGGY, ZOMATO, ZEPTO, BLINKIT = Platform.SWIGGY, Platform.ZOMATO, Platform.ZEPTO, Platform.BLINKIT


@pytest.fixture(scope="module")
def city():
    return simulate()  # 200 riders, 12 weeks, ~170k orders through the real Auditor: a few seconds


@pytest.fixture(scope="module")
def report(city):
    return insights(city.pool, load_rate_cards(), FUEL)


# --- Day 16: the simulated city ----------------------------------------------------------------

def test_the_same_seed_makes_the_same_city():
    a, b = simulate(riders=10, weeks=2), simulate(riders=10, weeks=2)
    assert a.pool == b.pool and a.planted == b.planted
    assert simulate(riders=10, weeks=2, seed=3).pool != a.pool


def test_the_city_looks_like_bengaluru_riders(city):
    assert len(city.riders) == 200 and city.orders == len(city.pool)
    assert 0.6 < sum(r.gps for r in city.riders) / 200 < 0.9
    assert {c.platform for c in city.pool} == {SWIGGY, ZOMATO, BLINKIT, ZEPTO, Platform.INSTAMART}
    assert all(c.zone is None and c.seconds is None for c in city.pool if not c.gps)  # area only comes from GPS
    per_rider_week = city.orders / 200 / 12
    assert 30 < per_rider_week < 120


def test_every_planted_issue_hit_enough_riders_to_be_seen(city):
    for p in city.planted:
        assert p.orders > 100 and p.riders >= K_MIN, p.name


def test_the_auditor_never_claims_more_than_was_taken(city):
    """It errs low: GPS km are trimmed, margins are given, and it can only claim what a rule states."""
    for p in city.planted:
        claimed = sum((f.amount or 0 for c in city.pool if c.platform == p.platform for f in c.flags
                       if f.kind == p.kind), Decimal("0"))
        assert 0 < claimed <= p.taken, p.name
        assert claimed >= p.taken * Decimal("0.5"), p.name  # but it does find most of it


def test_nothing_is_found_where_nothing_was_planted(city):
    planted = {(p.platform, p.kind) for p in city.planted}
    found = {(c.platform, f.kind.value) for c in city.pool for f in c.flags if f.category == V}
    assert found == planted


# --- Day 17: Collective Insights on the city ---------------------------------------------------

def test_the_planted_patterns_are_found_in_the_right_areas_and_weeks(report):
    found = {(p.platform, p.kind.value, p.zone): p.since for p in report.patterns}
    assert found == {
        (SWIGGY, "wait_undercounted", "Koramangala"): date(2026, 8, 17),
        (SWIGGY, "wait_undercounted", "HSR Layout"): date(2026, 8, 17),
        (ZOMATO, "km_undercounted", "Whitefield"): None,  # there from the start
        (ZOMATO, "km_undercounted", "Marathahalli"): None,
        (ZEPTO, "below_minimum_pay", None): date(2026, 9, 7),  # every area alike: reported platform-wide
    }
    # The 2% background noise of unpaid waits is never called a pattern.
    assert all(p.kind != FindingKind.WAIT_UNPAID for p in report.patterns)


def test_gps_findings_are_rated_against_gps_logged_orders_only(report, city):
    p = next(p for p in report.patterns if p.zone == "Whitefield")
    gps_orders = sum(1 for c in city.pool if c.platform == ZOMATO and c.zone == "Whitefield")
    assert p.checks == gps_orders
    assert Decimal("0.3") < p.rate < Decimal("0.5")  # planted on half the orders long enough to undercount


def test_the_rate_cut_shows_as_lower_pay_per_hour_for_the_same_riders(report):
    assert {i.platform for i in report.impacts} == {BLINKIT}  # the only card that changed
    everywhere = report.impacts[0]
    assert everywhere.zone is None and everywhere.since == date(2026, 9, 1)
    assert everywhere.per_hour_after < everywhere.per_hour_before and everywhere.change_pct < -20
    assert everywhere.riders >= K_MIN and everywhere.lost > 0
    assert everywhere.changes == ["Minimum pay per order went from ₹25 to ₹15"]
    by_zone = [i.change_pct for i in report.impacts[1:]]
    assert by_zone == sorted(by_zone)  # hardest-hit area first


def test_the_brief_has_numbers_and_no_rider_ids(report, city):
    text = brief(report)
    assert "Blinkit, all areas: net pay per hour after fuel fell" in text
    assert "Zomato paid for fewer km than riders' phones logged" in text and "Since the week of 17 Aug 2026" in text
    assert f"fewer than {K_MIN} riders are never shown" in text
    assert not any(c.rider in text for c in city.pool[:500])
    assert not any(r.worker_id in text for r in city.riders)


# --- Collective Insights on small pools: the rules one at a time ----------------------------------

DAY = date(2026, 9, 14)


def pool(riders: int, zone: str | None = "Koramangala", hit: bool = True, kind=FindingKind.WAIT_UNPAID,
         platform=SWIGGY, day=DAY, gps=True, per_rider: int = 1, tag: str = "r") -> list[Contribution]:
    flags = [Flag(kind=kind, category=V, amount=Decimal("10"))] if hit else []
    return [Contribution(rider=f"{tag}{i}", platform=platform, day=day, zone=zone, pay=Decimal("60"),
                         seconds=1800 if gps else None, km=Decimal("4") if gps else None, flags=flags)
            for i in range(riders) for _ in range(per_rider)]


def test_a_group_of_fewer_than_k_riders_is_never_shown():
    hidden = [0]
    few = pool(K_MIN - 1) + pool(20, zone="Jayanagar", hit=False, tag="o")
    assert patterns(few, hidden) == [] and hidden[0] == 1
    enough = pool(K_MIN) + pool(20, zone="Jayanagar", hit=False, tag="o")
    [p] = patterns(enough)
    assert (p.zone, p.riders, p.rate, p.rate_elsewhere) == ("Koramangala", K_MIN, 1, 0)


def test_the_same_rate_everywhere_is_reported_platform_wide_not_per_area():
    even = []
    for z, tag in (("Koramangala", "a"), ("Jayanagar", "b")):
        even += pool(6, zone=z, tag=tag) + pool(6, zone=z, hit=False, tag=tag + "x")
    [p] = patterns(even)
    assert p.zone is None and p.rate == Decimal("0.5") and p.riders == 12


def test_a_rare_finding_is_noise():
    assert patterns(pool(6) + pool(200, hit=False, tag="o")) == []  # 6 of 206 is under 5%


def test_onset_finds_the_week_it_started():
    weeks = [DAY + timedelta(weeks=w) for w in range(6)]
    group = []
    for w, monday in enumerate(weeks):
        group += pool(1, day=monday, hit=w >= 3, tag=f"w{w}a") + pool(1, day=monday, hit=False, tag=f"w{w}b")
    assert onset(group, FindingKind.WAIT_UNPAID) == weeks[3]
    steady = [c for w, monday in enumerate(weeks) for c in pool(2, day=monday, tag=f"s{w}")]
    assert onset(steady, FindingKind.WAIT_UNPAID) is None


def test_rate_impact_counts_only_riders_who_worked_both_sides():
    cards = [RateCard(platform=BLINKIT, effective_from=date(2026, 9, 1), min_per_order=Decimal("15")),
             RateCard(platform=BLINKIT, effective_from=date(2026, 6, 1), min_per_order=Decimal("25"))]
    before = date(2026, 8, 25)
    after = date(2026, 9, 8)

    def orders(riders, day, pay, tag):
        return [Contribution(rider=f"{tag}{i}", platform=BLINKIT, day=day, zone="HSR Layout", pay=Decimal(pay),
                             seconds=1800, km=Decimal("4")) for i in range(riders) for _ in range(5)]

    regulars = orders(K_MIN, before, "60", "r") + orders(K_MIN, after, "40", "r")
    newcomers = orders(10, after, "200", "n")  # only after: must not hide the cut
    [everywhere, hsr] = rate_impacts(regulars + newcomers, cards, FUEL)
    assert everywhere.zone is None and hsr.zone == "HSR Layout"
    # (₹60 − ₹10 fuel) per half hour = ₹100/h, then (₹40 − ₹10) = ₹60/h
    assert (hsr.riders, hsr.per_hour_before, hsr.per_hour_after, hsr.change_pct) == (K_MIN, 100, 60, -40)
    assert rate_impacts(orders(K_MIN - 1, before, "60", "r") + orders(K_MIN - 1, after, "40", "r"), cards, FUEL) == []


def test_an_empty_pool():
    r = insights([], load_rate_cards(), FUEL)
    assert (r.riders, r.checks, r.impacts, r.patterns) == (0, 0, [], [])
    assert brief(r) == "No audits in the pool yet."


# --- The pool in memory, and the bot feeding it -------------------------------------------------

def test_pseudonyms_are_stable_and_salted_per_database():
    a, b = Memory(":memory:"), Memory(":memory:")
    assert a.pseudonym("+919800000001") == a.pseudonym("+919800000001") != b.pseudonym("+919800000001")
    assert "9800000001" not in a.pseudonym("+919800000001")


def test_a_worker_can_take_their_contributions_back_out():
    m = Memory(":memory:")
    mine = [c.model_copy(update={"rider": m.pseudonym("w1")}) for c in pool(2)]
    m.add_to_pool(pool(3, tag="other") + mine)
    assert m.leave_pool("w1") == 2
    assert len(m.pool()) == 3


def bot_with(memory: Memory, order: Order) -> Orchestrator:
    result = EvidenceResult(screen_type=ScreenType.ORDER, order=order)
    return Orchestrator(memory, read_screen=lambda image, mime: result,
                        explain=lambda report, language: explain(report, model="", language=language))


def test_a_confirmed_order_joins_the_pool_with_its_area_and_time_but_not_who_or_where():
    memory = Memory(":memory:")
    r = Rider(LUNCH)
    done = r.order("SWG-1", idle=10)
    memory.save_track("w1", r.points, r.events)
    b = bot_with(memory, paid("SWG-1", done))
    b.handle(Message(worker_id="w1", image=b"png"))
    b.handle(Message(worker_id="w1", text="yes"))
    [c] = memory.pool()
    assert (c.zone, c.slot, c.day, c.seconds) == ("Koramangala", "lunch (11–3)", LUNCH.date(), 35 * 60)
    assert c.rider == memory.pseudonym("w1") and "SWG" not in c.model_dump_json()

    b.handle(Message(worker_id="w1", image=b"png"))  # the same screenshot again
    b.handle(Message(worker_id="w1", text="yes"))
    assert len(memory.pool()) == 1  # counted once


def test_an_order_without_a_logged_shift_joins_without_an_area():
    memory = Memory(":memory:")
    b = bot_with(memory, paid("SWG-2", LUNCH))
    b.handle(Message(worker_id="w2", image=b"png"))
    b.handle(Message(worker_id="w2", text="yes"))
    [c] = memory.pool()
    assert c.zone is None and c.seconds is None and c.slot == "lunch (11–3)"
