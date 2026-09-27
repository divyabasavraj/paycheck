from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from paycheck.schemas import (
    Deduction,
    DeductionType,
    Incentive,
    Order,
    Payout,
    PayoutStatement,
    Platform,
)


def make_order(**overrides):
    fields = dict(
        order_id="SWG-1001",
        platform=Platform.SWIGGY,
        completed_at=datetime(2026, 9, 20, 13, 5),
        pickup_distance_km=Decimal("1.2"),
        drop_distance_km=Decimal("3.4"),
        wait_minutes=12,
        base_pay=Decimal("25"),
        distance_pay=Decimal("18.50"),
        wait_pay=Decimal("0"),
        tip=Decimal("10"),
    )
    fields.update(overrides)
    return Order(**fields)


def test_order_total_pay_sums_components():
    assert make_order().total_pay == Decimal("53.50")


def test_order_rejects_negative_money():
    with pytest.raises(ValidationError):
        make_order(base_pay=Decimal("-1"))


def test_order_rejects_negative_distance():
    with pytest.raises(ValidationError):
        make_order(drop_distance_km=Decimal("-0.5"))


def test_money_accepts_strings_like_ocr_output():
    order = make_order(base_pay="₹25.00")
    assert order.base_pay == Decimal("25.00")


def test_incentive_shortfall():
    incentive = Incentive(
        name="Weekend 40 orders",
        target_orders=40,
        completed_orders=41,
        promised_amount=Decimal("600"),
        paid_amount=Decimal("0"),
    )
    assert incentive.target_met
    assert incentive.shortfall == Decimal("600")


def test_incentive_no_shortfall_when_target_missed():
    incentive = Incentive(
        name="Weekend 40 orders",
        target_orders=40,
        completed_orders=39,
        promised_amount=Decimal("600"),
        paid_amount=Decimal("0"),
    )
    assert not incentive.target_met
    assert incentive.shortfall == Decimal("0")


def test_payout_computed_net_and_reported_mismatch():
    payout = Payout(
        worker_id="w-1",
        platform=Platform.SWIGGY,
        period_start=date(2026, 9, 14),
        period_end=date(2026, 9, 20),
        orders=[make_order(), make_order(order_id="SWG-1002")],
        deductions=[
            Deduction(type=DeductionType.PLATFORM_FEE, amount=Decimal("10"), reason="Weekly ID fee")
        ],
        incentives=[
            Incentive(
                name="Weekend 40 orders",
                target_orders=40,
                completed_orders=41,
                promised_amount=Decimal("600"),
                paid_amount=Decimal("600"),
            )
        ],
        reported_net=Decimal("700"),
    )
    # 53.50 * 2 + 600 - 10
    assert payout.computed_net == Decimal("697.00")
    assert payout.reported_net - payout.computed_net == Decimal("3.00")


def test_payout_period_must_be_ordered():
    with pytest.raises(ValidationError):
        Payout(
            worker_id="w-1",
            platform=Platform.ZOMATO,
            period_start=date(2026, 9, 20),
            period_end=date(2026, 9, 14),
            reported_net=Decimal("0"),
        )


def test_weekly_summary_uses_order_earnings_when_no_order_list():
    statement = PayoutStatement(
        platform=Platform.SWIGGY,
        period_start=date(2026, 9, 14),
        period_end=date(2026, 9, 20),
        order_count=41,
        order_earnings="₹4,120",
        deductions=[Deduction(type=DeductionType.PLATFORM_FEE, amount=Decimal("10"))],
        reported_net=Decimal("4110"),
    )
    assert statement.computed_net == Decimal("4110")


def test_payout_attaches_worker_to_statement():
    statement = PayoutStatement(
        platform=Platform.ZEPTO,
        period_start=date(2026, 9, 14),
        period_end=date(2026, 9, 20),
        reported_net=Decimal("0"),
    )
    payout = Payout(worker_id="w-9", **statement.model_dump(exclude={"computed_net"}))
    assert payout.worker_id == "w-9"


# --- Day 3: fixes for mistakes seen in the live model runs ---

IST = ZoneInfo("Asia/Kolkata")


def test_order_id_drops_hash_prefix():
    assert make_order(order_id=" #SWG-88214").order_id == "SWG-88214"


def test_order_time_without_timezone_is_read_as_ist():
    order = make_order(completed_at="2026-09-19T13:42:00")
    assert order.completed_at == datetime(2026, 9, 19, 13, 42, tzinfo=IST)


def test_order_time_mislabelled_utc_keeps_screen_clock_time():
    # The screen shows 1:42 PM (India). A model adding "Z" must not shift it by 5.5 hours.
    order = make_order(completed_at="2026-09-19T13:42:00Z")
    assert order.completed_at == datetime(2026, 9, 19, 13, 42, tzinfo=IST)


def test_vague_deduction_label_is_not_an_explanation():
    deduction = Deduction(type=DeductionType.OTHER, amount="150", label="Adjustment", reason="Adjustment")
    assert deduction.label == "Adjustment"
    assert deduction.reason is None


def test_specific_deduction_reason_is_kept():
    deduction = Deduction(type=DeductionType.PLATFORM_FEE, amount="10", label="Partner ID fee",
                          reason="Partner ID fee")
    assert deduction.reason == "Partner ID fee"


def test_order_earnings_is_summed_from_line_items():
    statement = PayoutStatement(
        platform=Platform.INSTAMART,
        period_start=date(2026, 9, 7),
        period_end=date(2026, 9, 13),
        earnings_lines=[{"label": "Order pay", "amount": "2450"},
                        {"label": "Long-distance pay", "amount": "180"}],
        reported_net="2530",
    )
    assert statement.order_earnings == Decimal("2630")


def test_line_items_override_a_model_total_that_misses_lines():
    statement = PayoutStatement(
        platform=Platform.INSTAMART,
        period_start=date(2026, 9, 7),
        period_end=date(2026, 9, 13),
        order_earnings="2450",  # the model skipped the long-distance line
        earnings_lines=[{"label": "Order pay", "amount": "2450"},
                        {"label": "Long-distance pay", "amount": "180"}],
        reported_net="2530",
    )
    assert statement.order_earnings == Decimal("2630")


def test_specific_label_counts_as_the_reason():
    # Models disagree on whether "Platform fee" is a reason; code decides from the label.
    deduction = Deduction(type=DeductionType.PLATFORM_FEE, amount="20", label="Platform fee")
    assert deduction.reason == "Platform fee"


def test_vague_label_without_reason_stays_unexplained():
    deduction = Deduction(type=DeductionType.OTHER, amount="150", label="Adjustment")
    assert deduction.reason is None


def test_bonus_row_read_as_both_earnings_line_and_incentive_counts_once():
    # Live reads sometimes list "Streak bonus" under earnings too; counting it twice
    # would make the Auditor report a false ₹400 shortfall on a clean statement.
    s = PayoutStatement(
        platform=Platform.ZEPTO, period_start=date(2026, 9, 14), period_end=date(2026, 9, 20),
        earnings_lines=[{"label": "Order earnings", "amount": "2944"}, {"label": "Tips", "amount": "120"},
                        {"label": "Streak bonus (60 orders) ", "amount": "400"}],
        incentives=[Incentive(name="Streak Bonus (60 orders)", target_orders=60, completed_orders=64,
                              promised_amount=Decimal("400"), paid_amount=Decimal("400"))],
        deductions=[Deduction(type=DeductionType.OTHER, amount=Decimal("50"), label="Bag & T-shirt EMI")],
        reported_net=Decimal("3414"),
    )
    assert [line.label for line in s.earnings_lines] == ["Order earnings", "Tips"]
    assert s.computed_net == s.reported_net
