"""Run the Auditor on every mock screen's ground truth and print the findings next to the planted issue.

No model is called: this checks the Auditor alone. Image → report end to end comes on Day 5.

Run: uv run python scripts/audit_mocks.py
"""

import json
from pathlib import Path

from paycheck.auditor import audit_order, audit_statement, load_rate_cards
from paycheck.evidence import rupees
from paycheck.schemas import Order, PayoutStatement

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"

cards = load_rate_cards()
for screen in json.loads((MOCKS / "manifest.json").read_text()):
    if screen["kind"] not in ("payout_statement", "order"):  # nothing to audit
        continue
    truth = json.loads((MOCKS / f"{screen['name']}.json").read_text())
    report = (audit_order(Order(**truth), cards) if screen["kind"] == "order"
              else audit_statement(PayoutStatement(**truth), cards))
    print(f"\n=== {screen['name']}  ({report.subject})")
    print(f"  planted: {screen['planted_issue']}")
    for f in report.findings:
        amount = rupees(f.amount) if f.amount is not None else "amount unknown"
        print(f"  → {f.category} / {f.kind}: {amount}  [to {f.route}]")
        print(f"      {f.detail}")
        print(f"      rule: {f.rule}")
    for note in report.notes:
        print(f"  note: {note}")
    if not report.findings:
        print("  → no findings")
    if report.total_owed:
        print(f"  owed: {rupees(report.total_owed)}")
