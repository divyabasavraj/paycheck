import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from paycheck.evidence import EvidenceError, ScreenType, confirmation_text, extract, parse_model_json
from paycheck.image_quality import quality_problem
from paycheck.schemas import Platform

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"
PNG = (MOCKS / "zepto_weekly_clean.png").read_bytes()  # any sharp screen; the model is faked
BLURRY = (MOCKS / "swiggy_weekly_blurry.png").read_bytes()
TODAY = date(2026, 9, 25)


class FakeClient:
    """Stands in for the OpenAI client; records the request and returns a canned reply."""

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.request = None
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.request = kwargs
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        message = SimpleNamespace(content=reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


WEEKLY = {
    "screen_type": "payout_statement",
    "data": {
        "platform": "swiggy",
        "period_start": "2026-09-14",
        "period_end": "2026-09-20",
        "order_count": 41,
        "order_earnings": "₹4,120.00",
        "deductions": [{"type": "platform_fee", "amount": "10.00", "reason": "Partner ID fee"}],
        "incentives": [
            {
                "name": "Weekend bonus (40 orders)",
                "target_orders": 40,
                "completed_orders": 41,
                "promised_amount": "600",
                "paid_amount": "0",
            }
        ],
        "reported_net": "4110.00",
    },
}


def test_extracts_weekly_statement():
    client = FakeClient(json.dumps(WEEKLY))
    result = extract(PNG, client=client, model="vl-model")

    assert result.screen_type == ScreenType.PAYOUT_STATEMENT
    assert result.statement.platform == Platform.SWIGGY
    assert result.statement.order_earnings == Decimal("4120.00")
    assert result.statement.incentives[0].shortfall == Decimal("600")
    assert result.order is None


def test_sends_image_as_base64_data_url_with_zero_temperature():
    client = FakeClient(json.dumps(WEEKLY))
    extract(PNG, client=client, model="vl-model")

    assert client.request["model"] == "vl-model"
    assert client.request["temperature"] == 0
    content = client.request["messages"][-1]["content"]
    image_part = next(p for p in content if p["type"] == "image_url")
    assert image_part["image_url"]["url"].startswith("data:image/png;base64,")


def test_extracts_single_order():
    reply = {
        "screen_type": "order",
        "data": {
            "order_id": "SWG-88214",
            "platform": "swiggy",
            "completed_at": "2026-09-19T13:42:00",
            "wait_minutes": 27,
            "base_pay": "25",
            "distance_pay": "32",
            "wait_pay": "0",
        },
    }
    result = extract(PNG, client=FakeClient(json.dumps(reply)), model="vl-model")
    assert result.screen_type == ScreenType.ORDER
    assert result.order.total_pay == Decimal("57")


def test_unreadable_screen_returns_reason_not_data():
    reply = {"screen_type": "unknown", "data": None, "reason": "Image too blurry"}
    result = extract(PNG, client=FakeClient(json.dumps(reply)), model="vl-model")
    assert result.screen_type == ScreenType.UNKNOWN
    assert result.statement is None and result.order is None
    assert "blurry" in result.reason


def test_invalid_data_raises_evidence_error():
    bad = json.loads(json.dumps(WEEKLY))
    bad["data"]["reported_net"] = "-50"
    with pytest.raises(EvidenceError):
        extract(PNG, client=FakeClient(json.dumps(bad)), model="vl-model")


def test_parse_strips_reasoning_and_code_fences():
    raw = '<think>let me read the rows…</think>\nHere you go:\n```json\n{"a": 1}\n```'
    assert parse_model_json(raw) == {"a": 1}


def test_parse_rejects_non_json():
    with pytest.raises(EvidenceError):
        parse_model_json("Sorry, I can't read this image.")


def test_null_fields_are_treated_as_missing():
    reply = json.loads(json.dumps(WEEKLY))
    reply["data"]["orders"] = None
    reply["data"]["incentives"] = None
    result = extract(PNG, client=FakeClient(json.dumps(reply)), model="vl-model")
    assert result.statement.orders == []
    assert result.statement.incentives == []


# --- Day 3: hallucination guard ---


def test_sharp_mock_screens_pass_quality_check():
    for path in MOCKS.glob("*.png"):
        if path.name != "swiggy_weekly_blurry.png":
            assert quality_problem(path.read_bytes()) is None, path.name


def test_blurry_screen_fails_quality_check():
    assert "blurry" in quality_problem(BLURRY)


def test_non_image_fails_quality_check():
    assert quality_problem(b"not an image") is not None


def test_blurry_screen_is_refused_without_calling_the_model():
    client = FakeClient(json.dumps(WEEKLY))  # a model would happily "read" it
    result = extract(BLURRY, client=client, model="vl-model")
    assert result.screen_type == ScreenType.UNKNOWN
    assert result.statement is None
    assert client.calls == 0


def test_clean_statement_has_no_warnings():
    reply = json.loads(json.dumps(WEEKLY))
    reply["data"]["incentives"][0]["paid_amount"] = "600"
    reply["data"]["reported_net"] = "4710.00"
    result = extract(PNG, client=FakeClient(json.dumps(reply)), model="vl-model", today=TODAY)
    assert result.warnings == []


def test_dates_far_in_the_past_are_flagged():
    # The blurry-screen hallucination on Day 2 invented 2024 dates.
    reply = json.loads(json.dumps(WEEKLY))
    reply["data"]["period_start"], reply["data"]["period_end"] = "2024-03-04", "2024-03-10"
    result = extract(PNG, client=FakeClient(json.dumps(reply)), model="vl-model", today=TODAY)
    assert any("year" in w for w in result.warnings)


def test_future_dates_are_flagged():
    reply = json.loads(json.dumps(WEEKLY))
    reply["data"]["period_start"], reply["data"]["period_end"] = "2026-10-05", "2026-10-11"
    result = extract(PNG, client=FakeClient(json.dumps(reply)), model="vl-model", today=TODAY)
    assert any("future" in w for w in result.warnings)


def test_net_that_does_not_add_up_is_flagged_not_rejected():
    # Could be a misread OR real underpayment (the Instamart ₹80 gap), so the worker confirms
    # and the Auditor decides. Here the ₹600 bonus is unpaid: 4120 + 0 - 10 = 4110 adds up,
    # so make the net disagree.
    reply = json.loads(json.dumps(WEEKLY))
    reply["data"]["reported_net"] = "4030.00"
    result = extract(PNG, client=FakeClient(json.dumps(reply)), model="vl-model", today=TODAY)
    assert result.statement is not None
    assert any("4,110" in w and "4,030" in w for w in result.warnings)


def test_two_reads_that_disagree_are_flagged():
    second = json.loads(json.dumps(WEEKLY))
    second["data"]["incentives"][0]["paid_amount"] = "600"
    client = FakeClient(json.dumps(WEEKLY), json.dumps(second))
    result = extract(PNG, client=client, model="vl-model", reads=2, today=TODAY)
    assert client.calls == 2
    assert any("incentives[0].paid_amount" in w for w in result.warnings)


def test_two_reads_that_agree_add_no_warning():
    client = FakeClient(json.dumps(WEEKLY))
    result = extract(PNG, client=client, model="vl-model", reads=2, today=TODAY)
    assert client.calls == 2
    assert not any("read" in w for w in result.warnings)


# --- Day 3: confirm-with-user step ---


def test_confirmation_text_lists_what_was_read():
    result = extract(PNG, client=FakeClient(json.dumps(WEEKLY)), model="vl-model", today=TODAY)
    text = confirmation_text(result)
    for expected in ("Swiggy", "14 Sep", "20 Sep 2026", "41", "₹4,120", "Weekend bonus", "₹600",
                     "Partner ID fee", "₹10", "₹4,110"):
        assert expected in text, expected
    assert "correct" in text.lower()


def test_confirmation_text_calls_out_unexplained_deductions():
    reply = json.loads(json.dumps(WEEKLY))
    reply["data"]["deductions"] = [{"type": "other", "amount": "150", "label": "Adjustment",
                                    "reason": "Adjustment"}]
    reply["data"]["reported_net"] = "3970.00"
    result = extract(PNG, client=FakeClient(json.dumps(reply)), model="vl-model", today=TODAY)
    assert "no reason given" in confirmation_text(result)


def test_confirmation_text_for_unreadable_screen_asks_for_a_new_photo():
    result = extract(BLURRY, client=FakeClient(json.dumps(WEEKLY)), model="vl-model")
    assert "photo" in confirmation_text(result).lower()


def test_rupees_uses_indian_grouping():
    from paycheck.evidence import rupees
    assert rupees(Decimal("57")) == "₹57"
    assert rupees(Decimal("4120.00")) == "₹4,120"
    assert rupees(Decimal("123456.5")) == "₹1,23,456.50"
    assert rupees(Decimal("12345678")) == "₹1,23,45,678"


def test_read_disagreement_is_one_warning_without_derived_fields():
    second = json.loads(json.dumps(WEEKLY))
    second["data"]["incentives"][0]["paid_amount"] = "600"
    second["data"]["reported_net"] = "4710.00"
    client = FakeClient(json.dumps(WEEKLY), json.dumps(second))
    result = extract(PNG, client=client, model="vl-model", reads=2, today=TODAY)
    read_warnings = [w for w in result.warnings if "twice" in w]
    assert len(read_warnings) == 1
    assert "incentives[0].paid_amount" in read_warnings[0] and "reported_net" in read_warnings[0]
    assert "computed_net" not in read_warnings[0] and "shortfall" not in read_warnings[0]
