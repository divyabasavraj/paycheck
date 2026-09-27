import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from paycheck.auditor import (
    AuditReport,
    FindingCategory,
    FindingKind,
    RateCard,
    audit,
    audit_order,
    audit_statement,
    load_rate_cards,
)
from paycheck.evidence import EvidenceResult, ScreenType
from paycheck.schemas import Deduction, DeductionType, Incentive, Order, PayoutStatement, Platform

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"
CARDS = load_rate_cards()


def mock(name: str) -> PayoutStatement | Order:
    truth = json.loads((MOCKS / f"{name}.json").read_text())
    return Order(**truth) if "order_id" in truth else PayoutStatement(**truth)


def run(subject) -> AuditReport:
    return (audit_order if isinstance(subject, Order) else audit_statement)(subject, CARDS)


def statement(**overrides) -> PayoutStatement:
    fields = dict(platform=Platform.SWIGGY, period_start=date(2026, 9, 14), period_end=date(2026, 9, 20),
                  order_count=40, order_earnings=Decimal("2000"), reported_net=Decimal("2000"))
    fields.update(overrides)
    return PayoutStatement(**fields)


def order(**overrides) -> Order:
    fields = dict(order_id="SWG-1", platform=Platform.SWIGGY, completed_at=datetime(2026, 9, 19, 13, 0),
                  pickup_distance_km=Decimal("1"), drop_distance_km=Decimal("3"), wait_minutes=5,
                  base_pay=Decimal("25"), distance_pay=Decimal("20"))
    fields.update(overrides)
    return Order(**fields)


# --- The planted issue in every readable mock screen -------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("swiggy_weekly_missing_bonus", [(FindingKind.INCENTIVE_UNPAID, "600")]),
    ("zomato_weekly_unexplained_deduction", [(FindingKind.UNEXPLAINED_DEDUCTION, "150")]),
    ("blinkit_weekly_rate_cut", [(FindingKind.RATE_CUT, "960")]),
    ("zepto_weekly_clean", []),
    ("instamart_weekly_net_mismatch", [(FindingKind.NET_SHORTFALL, "80")]),
    ("swiggy_order_wait_unpaid", [(FindingKind.WAIT_UNPAID, "17")]),
    ("zomato_order_long_distance", [(FindingKind.DISTANCE_UNDERPAID, "20")]),
])
def test_mock_screens_find_exactly_the_planted_issue(name, expected):
    report = run(mock(name))
    assert [(f.kind, f.amount) for f in report.findings] == [(k, Decimal(a)) for k, a in expected]


def test_instamart_shortfall_counts_every_earnings_line():
    # What the Evidence agent actually returns: rows, not a total.
    s = statement(platform=Platform.INSTAMART, order_count=70, order_earnings=None,
                  earnings_lines=[{"label": "Order pay", "amount": "2450"},
                                  {"label": "Long-distance pay", "amount": "180"}],
                  deductions=[Deduction(type=DeductionType.PLATFORM_FEE, amount=Decimal("20"), label="Platform fee")],
                  reported_net=Decimal("2530"))
    [finding] = audit_statement(s, CARDS).findings
    assert finding.amount == Decimal("80")
    assert "₹2,610" in finding.detail and "₹2,530" in finding.detail


# --- Routing ------------------------------------------------------------------------------

def test_violations_go_to_advocate_and_rule_changes_to_collective():
    bonus = run(mock("swiggy_weekly_missing_bonus")).findings[0]
    cut = run(mock("blinkit_weekly_rate_cut")).findings[0]
    assert (bonus.category, bonus.route) == (FindingCategory.RULE_VIOLATION, "advocate")
    assert (cut.category, cut.route) == (FindingCategory.RULE_CHANGE, "collective")


def test_total_owed_counts_violations_only():
    s = statement(platform=Platform.BLINKIT, period_start=date(2026, 9, 14), order_count=96,
                  order_earnings=Decimal("1752"), reported_net=Decimal("1702"))
    report = audit_statement(s, CARDS)
    assert {f.kind for f in report.findings} == {FindingKind.NET_SHORTFALL, FindingKind.RATE_CUT}
    assert report.total_owed == Decimal("50")
    assert report.lost_to_rule_changes == Decimal("960")


# --- Statement rules ----------------------------------------------------------------------

def test_incentive_not_met_is_not_a_finding():
    s = statement(incentives=[Incentive(name="Bonus", target_orders=50, completed_orders=40,
                                        promised_amount=Decimal("600"))])
    assert audit_statement(s, CARDS).findings == []


def test_explained_deduction_is_not_a_finding():
    s = statement(deductions=[Deduction(type=DeductionType.PENALTY, amount=Decimal("50"), label="Late delivery")],
                  reported_net=Decimal("1950"))
    assert audit_statement(s, CARDS).findings == []


def test_small_rounding_gap_is_ignored():
    assert audit_statement(statement(reported_net=Decimal("1999.50")), CARDS).findings == []


def test_paid_more_than_the_lines_add_up_is_a_note_not_a_finding():
    report = audit_statement(statement(reported_net=Decimal("2100")), CARDS)
    assert report.findings == []
    assert any("more than" in n for n in report.notes)


def test_average_below_minimum_per_order():
    [finding] = audit_statement(statement(order_earnings=Decimal("800"), reported_net=Decimal("800")),
                                CARDS).findings
    assert (finding.kind, finding.amount) == (FindingKind.BELOW_MINIMUM_PAY, Decimal("200"))  # 40 × ₹25 − ₹800


def test_rate_card_is_chosen_by_period_date():
    # Before Blinkit's 1 Sep cut, ₹25/order applied: 96 orders for ₹1,752 was below minimum.
    s = statement(platform=Platform.BLINKIT, period_start=date(2026, 8, 17), period_end=date(2026, 8, 23),
                  order_count=96, order_earnings=Decimal("1752"), reported_net=Decimal("1752"))
    [finding] = audit_statement(s, CARDS).findings
    assert (finding.kind, finding.amount) == (FindingKind.BELOW_MINIMUM_PAY, Decimal("648"))


def test_old_rate_changes_stop_being_reported():
    s = statement(platform=Platform.BLINKIT, period_start=date(2027, 1, 4), period_end=date(2027, 1, 10),
                  order_count=96, order_earnings=Decimal("1752"), reported_net=Decimal("1752"))
    assert audit_statement(s, CARDS).findings == []


def test_no_rate_card_still_checks_the_statement_itself():
    s = statement(platform=Platform.RAPIDO, order_earnings=Decimal("10"), reported_net=Decimal("5"))
    report = audit_statement(s, CARDS)
    assert [f.kind for f in report.findings] == [FindingKind.NET_SHORTFALL]
    assert any("rate card" in n for n in report.notes)


# --- Order rules --------------------------------------------------------------------------

def test_clean_order_has_no_findings():
    assert audit_order(order(), CARDS).findings == []


def test_base_pay_below_minimum():
    [finding] = audit_order(order(base_pay=Decimal("20")), CARDS).findings
    assert (finding.kind, finding.amount) == (FindingKind.BELOW_MINIMUM_PAY, Decimal("5"))


def test_wait_within_free_minutes_needs_no_pay():
    assert audit_order(order(wait_minutes=10), CARDS).findings == []


def test_partly_paid_wait_reports_the_difference():
    [finding] = audit_order(order(wait_minutes=27, wait_pay=Decimal("10")), CARDS).findings
    assert finding.amount == Decimal("7")


def test_missing_trip_details_skip_distance_and_wait_checks():
    o = order(pickup_distance_km=None, drop_distance_km=None, wait_minutes=None, distance_pay=Decimal("0"))
    assert audit_order(o, CARDS).findings == []


def test_rules_a_card_leaves_out_are_skipped():
    # Blinkit's card has no wait or distance rules. (December: its Sep rate cut is no longer recent.)
    o = order(platform=Platform.BLINKIT, completed_at=datetime(2026, 12, 15, 13, 0),
              wait_minutes=40, distance_pay=Decimal("0"), base_pay=Decimal("15"))
    assert audit_order(o, CARDS).findings == []


def test_order_after_a_cut_reports_the_per_order_loss():
    o = order(platform=Platform.BLINKIT, base_pay=Decimal("15"))
    [finding] = audit_order(o, CARDS).findings
    assert (finding.kind, finding.amount) == (FindingKind.RATE_CUT, Decimal("10"))


def test_cut_to_a_rate_without_a_known_amount_still_reported():
    cards = [RateCard(platform=Platform.ZEPTO, effective_from=date(2026, 6, 1), per_km=Decimal("6"), paid_km="drop"),
             RateCard(platform=Platform.ZEPTO, effective_from=date(2026, 9, 1), per_km=Decimal("4"), paid_km="drop")]
    o = order(platform=Platform.ZEPTO, distance_pay=Decimal("12"))
    [finding] = audit_order(o, cards).findings
    assert finding.kind == FindingKind.RATE_CUT and "per km" in finding.detail


# --- Entry point --------------------------------------------------------------------------

def test_audit_takes_an_evidence_result():
    result = EvidenceResult(screen_type=ScreenType.ORDER, order=mock("swiggy_order_wait_unpaid"))
    assert [f.kind for f in audit(result, CARDS).findings] == [FindingKind.WAIT_UNPAID]


def test_audit_refuses_an_unreadable_screen():
    with pytest.raises(ValueError):
        audit(EvidenceResult(screen_type=ScreenType.UNKNOWN, reason="blurry"), CARDS)
