"""Advocate: an audit's rule violations → a complaint the worker can file, and the deadlines after it.

The escalation ladder is data, not code (data/escalation/<state>.json): in-app support, then
the platform's Internal Dispute Resolution Committee (IDRC), then the state Welfare Board. Each
step lists its deadlines and where each number comes from, because the Act, the draft Rules and
the notified Rules disagree, and a wrong deadline could cost a worker their complaint.

The model writes only the body of the complaint, from the audit's numbers. It's checked like the
Explainer's text: every ₹ amount must come from the audit and the amount owed must be there. Legal
citations, deadlines and requests are added by code from the hand-checked ladder, so the model
never states the law. If the check fails, a fixed template is used instead.

Nothing is sent by PayCheck. The worker reads the draft and approves it with SEND; that starts
the clocks. (Platforms have no complaint API; the worker pastes it into the app.)
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from paycheck.auditor import AuditReport, FindingCategory
from paycheck.config import settings
from paycheck.evidence import rupees
from paycheck.explainer import amounts_in, unsupported_amounts
from paycheck.i18n import tr
from paycheck.llm import get_client

LADDERS = Path(__file__).resolve().parents[2] / "data" / "escalation"

StepId = Literal["in_app", "idrc", "board"]


class Deadline(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    label: str
    days: int
    # Working days skip Sundays; Saturdays count only for the worker's own windows (see due_date).
    working: bool
    # What starts the clock: the payout/order date, the day this step was filed, or the day the step before it was filed.
    start: Literal["issued", "filed", "previous"] = Field("filed", alias="from")
    source: str
    verified: bool = True  # False = one secondary source only; shown as approximate


class Step(BaseModel):
    id: StepId
    name: str
    to: str
    how: str
    file_within: Deadline | None = None  # the worker's window to start this step
    deadlines: list[Deadline] = []  # the platform's deadlines once it's filed
    follow_up_days: int | None = None
    request: str | None = None  # a line the complaint must end with
    note: str | None = None


class LegalBasis(BaseModel):
    text: str
    url: str
    kinds: list[str] = []  # the finding kinds it supports; empty = every complaint


class Ladder(BaseModel):
    state: str
    checked_on: date
    law: str
    legal_basis: list[LegalBasis]
    steps: list[Step]

    def step(self, step_id: str) -> Step:
        return next(s for s in self.steps if s.id == step_id)

    def next_step(self, step_id: str) -> Step | None:
        ids = [s.id for s in self.steps]
        i = ids.index(step_id) + 1
        return self.steps[i] if i < len(ids) else None


def load_ladder(state: str, folder: Path = LADDERS) -> Ladder:
    path = folder / f"{state.strip().lower()}.json"
    if not path.exists():
        raise ValueError(f"No escalation ladder for {state!r} yet.")
    return Ladder.model_validate_json(path.read_text())


def due_date(start: date, deadline: Deadline, platform_side: bool) -> date:
    """The last day of a deadline counted from `start`.

    Public holidays aren't known, so the count leans toward the worker. Their own windows
    count Saturdays as working days (a day earlier, never too late to file). The platform's
    deadlines skip Saturdays (a day later, never calling a reply late when it isn't).
    """
    if not deadline.working:
        return start + timedelta(days=deadline.days)
    day, left = start, deadline.days
    while left:
        day += timedelta(days=1)
        if day.weekday() < (5 if platform_side else 6):
            left -= 1
    return day


class Appeal(BaseModel):
    platform: str
    subject: str
    step: StepId
    amount: str  # "₹600.00", for lists
    text: str
    source: Literal["model", "template"]
    problem: str | None = None  # why the template was used


class Clock(BaseModel):
    label: str
    due: date
    days_left: int
    approximate: bool


def clocks(ladder: Ladder, step_id: str, issued: date | None, filed: date | None,
           previous: date | None, today: date) -> list[Clock]:
    """The dates that matter at a step: the worker's window to file it (until they have), the
    platform's deadlines and a follow-up reminder (once they have), and the next step's window."""
    step = ladder.step(step_id)
    here = {"issued": issued, "filed": filed, "previous": previous}
    items: list[tuple[Deadline, date | None, bool]] = []  # (deadline, clock start, platform's side?)
    if step.file_within and not filed:
        items.append((step.file_within, here[step.file_within.start], False))
    if filed:
        items += [(d, here[d.start], True) for d in step.deadlines]
        if step.follow_up_days:
            items.append((Deadline(label="Move to the next step if it isn't fixed by", days=step.follow_up_days,
                                   working=False, source="PayCheck's reminder"), filed, False))
    if (nxt := ladder.next_step(step_id)) and nxt.file_within:  # its window runs while this step is tried
        items.append((nxt.file_within, {"issued": issued, "filed": None, "previous": filed}[nxt.file_within.start], False))
    out = [Clock(label=d.label, due=(due := due_date(start, d, platform_side)), days_left=(due - today).days,
                 approximate=not d.verified)
           for d, start, platform_side in items if start is not None]
    return sorted(out, key=lambda c: c.due)


SYSTEM_PROMPT = """You write a complaint for an Indian delivery worker to {to}, about their {platform} {subject}.
The problems below were found by exact code. Write only the body of the complaint, in English.

Rules:
- Use only amounts that appear in the problems. Never calculate, add up, round or invent a number. \
Write money as ₹ followed by digits (e.g. ₹1,250).
- First sentence: what is wrong and the total owed, {total}.
- Then one short line per problem, with its numbers.
- End by asking for {total} to be paid.
- Polite and firm. Plain text, no headings, no markdown, under 150 words.
- Don't cite laws, rules, sections, deadlines or links; those are added separately.
- Don't invent names or IDs. Write [Partner ID] where the worker's ID goes.
{history}"""


def draft(report: AuditReport, ladder: Ladder, step_id: str = "in_app", history: str = "",
          client=None, model: str | None = None) -> Appeal:
    """A complaint for this step of the ladder. `history` says what's been tried ("in-app ticket on 2 Oct")."""
    violations = report.model_copy(update={
        "findings": [f for f in report.findings if f.category == FindingCategory.RULE_VIOLATION], "notes": []})
    if not violations.findings:
        raise ValueError("Nothing to appeal: the audit found no rule violations.")
    step = ladder.step(step_id)
    platform = report.platform.value.title()
    to = step.to.format(platform=platform)

    def done(body: str, source: str, problem: str | None = None) -> Appeal:
        return Appeal(platform=report.platform.value, subject=report.subject, step=step.id,
                      amount=rupees(violations.total_owed), text=_finish(body, step, ladder, to, violations),
                      source=source, problem=problem)

    model = settings.text_model if model is None else model
    if not model:
        return done(template_body(violations, history), "template", "TEXT_MODEL is not set.")
    total = rupees(violations.total_owed)
    try:
        response = (client or get_client()).chat.completions.create(
            model=model,
            temperature=0,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT.format(
                    to=to, platform=platform, subject=report.subject, total=total,
                    history=f"- Say this was already tried: {history}" if history else "")},
                {"role": "user", "content": violations.model_dump_json(
                    include={"platform", "subject", "findings", "total_owed"}, indent=1)},
            ],
        )
        body = re.sub(r"<think>.*?</think>", "", response.choices[0].message.content or "", flags=re.DOTALL).strip()
    except Exception as e:  # provider down: the template still gets the worker a complaint
        return done(template_body(violations, history), "template", f"Model call failed: {e}")

    if problem := body_problem(body, violations):
        return done(template_body(violations, history), "template", problem)
    return done(body, "model")


def body_problem(body: str, report: AuditReport) -> str | None:
    """Why the model's complaint can't be sent, or None."""
    if not body:
        return "Model gave an empty reply."
    if extra := unsupported_amounts(body, report):
        return "Model mentioned amounts not in the audit: " + ", ".join(rupees(a) for a in sorted(extra))
    if report.total_owed not in amounts_in(body):
        return f"Model left out the amount owed, {rupees(report.total_owed)}."
    if re.search(r"https?://|\bsection\s+\d|\bact,?\s+20\d\d", body, re.IGNORECASE):
        return "Model cited law or links; only the checked ladder may do that."
    return None


def template_body(report: AuditReport, history: str = "") -> str:
    platform = report.platform.value.title()
    lines = [f"I am a {platform} delivery partner (Partner ID: [Partner ID]). My {report.subject} was "
             f"underpaid by {rupees(report.total_owed)}, going by {platform}'s own pay rules:", ""]
    lines += [f"- {f.detail}" for f in report.findings]
    if history:
        lines += ["", f"I have already raised this: {history}. It has not been fixed."]
    lines += ["", f"Please pay me {rupees(report.total_owed)} and explain each deduction."
              if any(f.kind == "unexplained_deduction" for f in report.findings)
              else f"Please pay me {rupees(report.total_owed)}."]
    return "\n".join(lines)


def _finish(body: str, step: Step, ladder: Ladder, to: str, report: AuditReport) -> str:
    """Address, legal basis and the step's request: all from the checked ladder, never the model."""
    parts = [f"To: {to}", "", body.strip()]
    kinds = {f.kind.value for f in report.findings}
    if step.id != "in_app":  # support agents don't need the Act; the committee and Board do
        parts += ["", "Legal basis:"] + [f"- {b.text} ({b.url})" for b in ladder.legal_basis
                                         if not b.kinds or kinds & set(b.kinds)]
    if step.request:
        parts += ["", step.request]
    return "\n".join(parts)


def how_to_file(step: Step, platform: str, language: str = "English") -> str:
    return tr(language, step.how, platform=platform.title())
