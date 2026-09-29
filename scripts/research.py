"""Ask the Rights Researcher one question, or run the set the Bengaluru demo needs.

Run:
  uv run python scripts/research.py law --state karnataka
  uv run python scripts/research.py grievance --platform swiggy --state karnataka
  uv run python scripts/research.py rate_card --platform blinkit
  uv run python scripts/research.py --demo            # everything the demo story uses
  add --refresh to skip the cache (data/paycheck.db)

Rate candidates are printed for a person to check. Copy one into data/rate_cards.json only
after opening the link and reading the quote in context.
"""

import argparse

import httpx

from paycheck.evidence import rupees
from paycheck.researcher import TOPICS, Brief, ResearchCache, Researcher

DEMO = [
    ("law", None, "karnataka"),
    ("grievance", "swiggy", "karnataka"),
    ("grievance", "blinkit", "karnataka"),
    ("incentives", "swiggy", None),
    *[("rate_card", p, None) for p in ("swiggy", "zomato", "blinkit", "zepto", "instamart")],
]


def show(brief: Brief) -> None:
    print(f"\n=== {brief.topic}: {brief.subject}   ({brief.fetched_at:%d %b %Y}, {len(brief.sources)} results)")
    print(f"  query: {brief.query}")
    if brief.problem:
        print(f"  ! {brief.problem}")
    for fact in brief.facts:
        print(f"  • {fact.claim}\n      \"{fact.quote}\"\n      [{fact.kind}] {fact.url}")
    for rate in brief.rates:
        value = rupees(rate.value) if "km" not in rate.field and "minutes" not in rate.field else rate.value
        since = f" from {rate.effective_from}" if rate.effective_from else ""
        print(f"  ₹ candidate (unverified): {rate.field} = {value}{since}\n      \"{rate.quote}\"\n      [{rate.kind}] {rate.url}")
    if brief.source == "sources" or not brief.facts:  # still worth a look
        for s in brief.sources:
            print(f"  - {s.title}\n      {s.url}")
    if brief.rejected:
        print(f"  dropped {len(brief.rejected)} unsupported:")
        for r in brief.rejected:
            print(f"    x {r}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("topic", nargs="?", choices=list(TOPICS))
    parser.add_argument("--platform")
    parser.add_argument("--state")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    if not args.demo and not args.topic:
        parser.error("give a topic or --demo")

    researcher = Researcher(ResearchCache())
    jobs = DEMO if args.demo else [(args.topic, args.platform, args.state)]
    for topic, platform, state in jobs:
        try:
            brief = researcher.research(topic, platform=platform, state=state, refresh=args.refresh)
        except (RuntimeError, httpx.HTTPError) as e:  # no key, bad key, or search down
            raise SystemExit(f"Search failed: {e}") from e
        show(brief)


if __name__ == "__main__":
    main()
