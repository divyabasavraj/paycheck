"""Score a vision model's screenshot reading against the ground-truth mock screens.

Run: uv run python scripts/score_evidence.py                     # uses VISION_MODEL from .env
     uv run python scripts/score_evidence.py --model llama3.2-vision:11b
     uv run python scripts/score_evidence.py --provider gemini --model gemini-2.5-flash --delay 15

Prints per-screen mistakes, overall field accuracy, whether the unreadable screen was
refused (instead of hallucinated), and seconds per image. Saves results to data/scores/.
"""

import argparse
import json
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openai import APIError

from paycheck.config import PROVIDERS, settings, use_provider
from paycheck.evidence import EvidenceError, ScreenType, extract

ROOT = Path(__file__).resolve().parent.parent
MOCKS = ROOT / "data" / "mock_screens"
SCORES = ROOT / "data" / "scores"


def same(got, want) -> bool:
    if want is None:
        return got is None
    if got is None:
        return str(want) in ("0", "0.00")  # an omitted zero amount is fine
    try:
        return Decimal(str(got)) == Decimal(str(want))
    except (InvalidOperation, ValueError):
        pass
    try:  # screen times: compare the clock time shown (the truth files have no timezone)
        return datetime.fromisoformat(str(got)).replace(tzinfo=None) == datetime.fromisoformat(str(want))
    except ValueError:
        return str(got).strip() == str(want).strip()


def compare(got: dict, truth: dict) -> tuple[int, list[str]]:
    """Return (fields checked, list of mistakes)."""
    checked, mistakes = 0, []
    for key, want in truth.items():
        if key in ("deductions", "incentives"):
            items = got.get(key) or []
            checked += 1
            if len(items) != len(want):
                mistakes.append(f"{key}: {len(items)} items, expected {len(want)}")
                continue
            for i, (g, w) in enumerate(zip(items, want)):
                for field, value in w.items():
                    if field == "name":
                        continue
                    checked += 1
                    if field == "reason":  # only care whether a reason exists
                        if (value is None) != (g.get(field) is None):
                            mistakes.append(f"{key}[{i}].reason: got {g.get(field)!r}, expected {value!r}")
                    elif not same(g.get(field), value):
                        mistakes.append(f"{key}[{i}].{field}: got {g.get(field)}, expected {value}")
        else:
            checked += 1
            if not same(got.get(key), want):
                mistakes.append(f"{key}: got {got.get(key)}, expected {want}")
    return checked, mistakes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=PROVIDERS, help="override LLM_BASE_URL/LLM_API_KEY from .env")
    parser.add_argument("--model", default=settings.vision_model)
    parser.add_argument("--delay", type=float, default=0, help="seconds to wait between images (free-tier rate limits)")
    args = parser.parse_args()
    if args.provider:
        use_provider(args.provider)

    manifest = json.loads((MOCKS / "manifest.json").read_text())
    total_checked = total_wrong = 0
    refused_unreadable = None
    timings, rows = [], []

    print(f"Model: {args.model}  @ {settings.llm_base_url}\n")
    for i, entry in enumerate(manifest):
        if i and args.delay:
            time.sleep(args.delay)
        name, kind = entry["name"], entry["kind"]
        start = time.perf_counter()
        try:
            result = extract((MOCKS / f"{name}.png").read_bytes(), model=args.model)
            error = None
        except (EvidenceError, APIError) as e:
            result, error = None, str(e).splitlines()[0][:120]
        seconds = time.perf_counter() - start
        timings.append(seconds)

        if kind == "unreadable":
            refused = result is not None and result.screen_type == ScreenType.UNKNOWN
            refused_unreadable = refused
            verdict = "refused (good)" if refused else ("ERROR: " + error if error else "HALLUCINATED a reading")
            print(f"{name:38} {seconds:5.1f}s  {verdict}")
            rows.append(dict(name=name, seconds=seconds, refused=refused, error=error))
            continue

        truth = json.loads((MOCKS / f"{name}.json").read_text())
        if error or result is None:
            n = len(truth)
            total_checked += n
            total_wrong += n
            print(f"{name:38} {seconds:5.1f}s  ERROR: {error}")
            rows.append(dict(name=name, seconds=seconds, error=error))
            continue

        extracted = result.statement or result.order or result.rate_card
        got = extracted.model_dump(mode="json") if extracted else {}
        got.pop("source", None)  # set by code, not read off the screen
        checked, mistakes = compare(got, truth)
        total_checked += checked
        total_wrong += len(mistakes)
        print(f"{name:38} {seconds:5.1f}s  {'perfect' if not mistakes else '; '.join(mistakes)}")
        rows.append(dict(name=name, seconds=seconds, checked=checked, mistakes=mistakes))

    accuracy = 100 * (total_checked - total_wrong) / total_checked if total_checked else 0
    avg = sum(timings) / len(timings)
    print(f"\nField accuracy: {accuracy:.1f}%  ({total_checked - total_wrong}/{total_checked})")
    print(f"Unreadable screen refused: {'yes' if refused_unreadable else 'NO'}")
    print(f"Average time per image: {avg:.1f}s")

    SCORES.mkdir(parents=True, exist_ok=True)
    out = SCORES / f"{args.provider or 'default'}__{args.model.replace('/', '_').replace(':', '_')}.json"
    out.write_text(json.dumps(dict(model=args.model, endpoint=settings.llm_base_url, accuracy=accuracy,
                                   refused_unreadable=refused_unreadable, avg_seconds=avg, screens=rows),
                              indent=2))
    print(f"Saved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
