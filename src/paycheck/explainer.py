"""Explainer: Auditor findings → a short message the worker understands, via a Nemotron text model.

The model gets the numbers; it never makes them. Its reply is checked before the worker
sees it: every ₹ amount in the text must appear in the audit, and the amount owed must be
in it. If the check fails (or the model is down), the worker gets a plain template built
from the same findings instead. A slightly stiffer message beats a wrong number in an appeal.
"""

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from paycheck.auditor import AuditReport, FindingCategory
from paycheck.config import settings
from paycheck.evidence import rupees
from paycheck.llm import get_client

# ₹600, ₹ 1,23,456.50, Rs 150, Rs. 17, INR 20
_AMOUNT = re.compile(r"(?:₹|\bRs\.?|\bINR)\s?(\d[\d,]*(?:\.\d+)?)")

SYSTEM_PROMPT = """You explain a pay check to an Indian food or grocery delivery worker, in {language}.
The check below was done by exact code. Your only job is to put it in simple words.

Rules:
- Use only amounts that appear in the check. Never calculate, add up, round or invent a number. \
Write money as ₹ followed by digits, the way the check writes it (e.g. ₹1,250).
- If total_owed is more than 0, say that amount in the first sentence.
- rule_violation: the platform paid less than its own rules say. Say the worker can appeal, \
and that I can help write the appeal.
- rule_change: paid correctly, but the rules got worse. Say it is not a mistake one person can \
appeal, but it is being counted together with other workers' reports.
- No findings: say nothing wrong was found.
- Mention a note only if it changes what the worker should do.
- Short, friendly sentences. No jargon (don't say "rule_violation", "finding" or "audit"). \
No headings or tables. Under 120 words."""


class Explanation(BaseModel):
    text: str
    source: Literal["model", "template"]
    problem: str | None = None  # why the template was used instead of the model


def explain(report: AuditReport, client=None, model: str | None = None, language: str = "English") -> Explanation:
    model = settings.text_model if model is None else model
    if not model:
        return _template(report, "TEXT_MODEL is not set.")
    try:
        client = client or get_client()
        response = client.chat.completions.create(
            model=model,
            temperature=0,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT.format(language=language)},
                {"role": "user", "content": report.model_dump_json(indent=1)},
            ],
        )
        raw = response.choices[0].message.content or ""
    except Exception as e:  # any provider failure: the worker still gets the template
        return _template(report, f"Model call failed: {e}")

    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    if not text:
        return _template(report, "Model gave an empty reply.")
    if extra := unsupported_amounts(text, report):
        return _template(report, "Model mentioned amounts not in the audit: "
                         + ", ".join(rupees(a) for a in sorted(extra)))
    if report.total_owed > 0 and report.total_owed not in amounts_in(text):
        return _template(report, f"Model left out the amount owed, {rupees(report.total_owed)}.")
    return Explanation(text=text, source="model")


def amounts_in(text: str) -> set[Decimal]:
    return {Decimal(m.replace(",", "")) for m in _AMOUNT.findall(text)}


def unsupported_amounts(text: str, report: AuditReport) -> set[Decimal]:
    """Amounts in `text` that the audit never mentions."""
    allowed = {report.total_owed, report.lost_to_rule_changes}
    allowed |= {f.amount for f in report.findings if f.amount is not None}
    for words in [*report.notes, *(f.detail for f in report.findings), *(f.rule for f in report.findings)]:
        allowed |= amounts_in(words)
    return amounts_in(text) - allowed


def template_text(report: AuditReport) -> str:
    """The same findings in fixed wording. Used whenever the model's version can't be trusted."""
    platform = report.platform.value.title()
    violations = [f for f in report.findings if f.category == FindingCategory.RULE_VIOLATION]
    changes = [f for f in report.findings if f.category == FindingCategory.RULE_CHANGE]

    if violations:
        lines = [f"I checked your {platform} {report.subject}. {platform} owes you {rupees(report.total_owed)}.",
                 "", "Paid less than the rules say (you can appeal these, and I can help write it):"]
        lines += [f"• {f.detail} Rule: {f.rule.rstrip('.')}." for f in violations]
    elif changes:
        lines = [f"I checked your {platform} {report.subject}. You were paid what the current rules say."]
    else:
        lines = [f"I checked your {platform} {report.subject} and found nothing wrong."]

    if changes:
        lines += ["", "Rules that got worse (not a mistake, so not something to appeal alone; "
                  "I'm counting it together with other workers' reports):"]
        lines += [f"• {f.detail}" for f in changes]
    if report.notes:
        lines += [""] + [f"Note: {n}" for n in report.notes]
    return "\n".join(lines)


def _template(report: AuditReport, problem: str) -> Explanation:
    return Explanation(text=template_text(report), source="template", problem=problem)
