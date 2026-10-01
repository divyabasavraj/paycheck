import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from paycheck.auditor import audit_order, audit_statement, load_rate_cards
from paycheck.explainer import amounts_in, explain, template_text, unsupported_amounts
from paycheck.schemas import Order, PayoutStatement

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"
CARDS = load_rate_cards()
READABLE = [s["name"] for s in json.loads((MOCKS / "manifest.json").read_text()) if s["kind"] in ("payout_statement", "order")]


def report(name: str):
    truth = json.loads((MOCKS / f"{name}.json").read_text())
    if "order_id" in truth:
        return audit_order(Order(**truth), CARDS)
    return audit_statement(PayoutStatement(**truth), CARDS)


class FakeClient:
    def __init__(self, reply: str | Exception):
        self.reply = reply
        self.request = None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.request = kwargs
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.reply))])


# --- Reading amounts out of text ----------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("You are owed ₹600.", {Decimal("600")}),
    ("₹1,23,456.50 and ₹ 80", {Decimal("123456.50"), Decimal("80")}),
    ("Rs 150 or Rs. 17 or INR 20", {Decimal("150"), Decimal("17"), Decimal("20")}),
    ("41 of 40 orders, no money here", set()),
])
def test_amounts_in(text, expected):
    assert amounts_in(text) == expected


def test_amount_formatting_does_not_matter():
    assert amounts_in("₹600.00") == amounts_in("₹600")


# --- The template (no model) --------------------------------------------------------------

def test_template_for_violation_says_owed_and_appealable():
    text = template_text(report("swiggy_weekly_missing_bonus"))
    assert "₹600" in text
    assert "appeal" in text.lower()


def test_template_for_clean_statement_says_all_good():
    text = template_text(report("zepto_weekly_clean"))
    assert "nothing wrong" in text.lower()
    assert "owed" not in text.lower()


def test_template_for_rate_cut_is_not_money_owed():
    text = template_text(report("blinkit_weekly_rate_cut"))
    assert "₹960" in text
    assert "not a mistake" in text.lower()
    assert "owed" not in text.lower()


@pytest.mark.parametrize("name", READABLE)
def test_template_passes_its_own_number_check(name):
    r = report(name)
    assert unsupported_amounts(template_text(r), r) == set()


# --- The model explanation and its guard --------------------------------------------------

def test_uses_model_text_when_every_amount_comes_from_the_audit():
    reply = "Swiggy owes you ₹600: you hit 41 of 40 orders but the bonus wasn't paid. You can appeal."
    client = FakeClient(reply)
    result = explain(report("swiggy_weekly_missing_bonus"), client=client, model="text-model")

    assert result.source == "model"
    assert result.text == reply
    assert client.request["model"] == "text-model"
    prompt = json.dumps(client.request["messages"], ensure_ascii=False)
    assert "₹600" in prompt and "incentive_unpaid" in prompt


def test_language_is_passed_to_the_model():
    client = FakeClient("Swiggy ने आपको ₹600 कम दिए।")
    explain(report("swiggy_weekly_missing_bonus"), client=client, model="m", language="Hindi")
    assert "Hindi" in json.dumps(client.request["messages"], ensure_ascii=False)


def test_invented_amount_falls_back_to_template():
    r = report("swiggy_weekly_missing_bonus")
    result = explain(r, client=FakeClient("You are owed ₹600 plus ₹250 interest."), model="m")

    assert result.source == "template"
    assert result.text == template_text(r)
    assert "₹250" in result.problem


def test_leaving_out_the_amount_owed_falls_back_to_template():
    result = explain(report("swiggy_weekly_missing_bonus"),
                     client=FakeClient("Your bonus wasn't paid. You can appeal."), model="m")
    assert result.source == "template"
    assert "₹600" in result.problem


@pytest.mark.parametrize("reply", [RuntimeError("503 from provider"), "", "<think>₹600 hmm</think>"])
def test_model_failure_or_empty_reply_falls_back_to_template(reply):
    r = report("swiggy_weekly_missing_bonus")
    result = explain(r, client=FakeClient(reply), model="m")
    assert result.source == "template"
    assert result.text == template_text(r)


def test_reasoning_is_stripped_from_model_reply():
    reply = "<think>Total owed is ₹999? No.</think>Swiggy owes you ₹600 for the unpaid bonus."
    result = explain(report("swiggy_weekly_missing_bonus"), client=FakeClient(reply), model="m")
    assert result.source == "model"
    assert result.text == "Swiggy owes you ₹600 for the unpaid bonus."


def test_no_model_configured_uses_template():
    r = report("zepto_weekly_clean")
    result = explain(r, client=FakeClient("unused"), model="")
    assert result.source == "template"
