"""End to end: payout screenshot → what I read → (worker confirms) → audit → plain-language report.

Run: uv run python scripts/check_pay.py path/to/screen.png          # asks you to confirm the read
     uv run python scripts/check_pay.py path/to/screen.png --yes    # skip the confirm step
     uv run python scripts/check_pay.py --truth zomato_order_long_distance   # mock ground truth, no vision call
     uv run python scripts/check_pay.py --all --yes                 # every mock screen
Add --language Hindi to get the report in another language.
"""

import argparse
import json
from pathlib import Path

from openai import APIError

from paycheck.auditor import audit
from paycheck.evidence import EvidenceError, EvidenceResult, ScreenType, confirmation_text, extract, rupees
from paycheck.explainer import explain
from paycheck.schemas import Order, PayoutStatement

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("images", nargs="*", type=Path)
parser.add_argument("--truth", metavar="MOCK", help="use a mock screen's ground-truth JSON instead of reading an image")
parser.add_argument("--all", action="store_true", help="every mock screen")
parser.add_argument("--yes", action="store_true", help="accept the read without asking")
parser.add_argument("--language", default="English")
args = parser.parse_args()


def read(path: Path) -> EvidenceResult | None:
    mime = "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    try:
        return extract(path.read_bytes(), mime=mime, reads=2)
    except (EvidenceError, APIError) as e:
        print("  Couldn't read the screenshot:", e)
        return None


def from_truth(name: str) -> EvidenceResult:
    truth = json.loads((MOCKS / f"{name}.json").read_text())
    if "order_id" in truth:
        return EvidenceResult(screen_type=ScreenType.ORDER, order=Order(**truth))
    return EvidenceResult(screen_type=ScreenType.PAYOUT_STATEMENT, statement=PayoutStatement(**truth))


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip().lower()
    except EOFError:  # not a terminal: treat as "no"
        return ""


def check(result: EvidenceResult) -> None:
    print("\n--- 1. What I read ---\n" + confirmation_text(result))
    if result.screen_type == ScreenType.UNKNOWN:
        return
    if not args.yes and ask("\n[y/N] ") not in {"y", "yes"}:
        print("  Stopped: fix the numbers and send again.")
        return

    report = audit(result)
    print("\n--- 2. Audit (code, no LLM) ---")
    for f in report.findings:
        amount = rupees(f.amount) if f.amount is not None else "amount unknown"
        print(f"  {f.category} / {f.kind}: {amount} → {f.route}")
    if not report.findings:
        print("  no findings")

    explanation = explain(report, language=args.language)
    print(f"\n--- 3. Report for the worker ({explanation.source}) ---\n{explanation.text}")
    if explanation.problem:
        print(f"\n  (template used: {explanation.problem})")


if args.truth:
    runs = [(args.truth, lambda: from_truth(args.truth))]
else:
    paths = sorted(MOCKS.glob("*.png")) if args.all else args.images
    if not paths:
        parser.error("give an image, --truth MOCK, or --all")
    runs = [(p.name, lambda p=p: read(p)) for p in paths]

for name, get in runs:
    print(f"\n=== {name}")
    if result := get():
        check(result)
