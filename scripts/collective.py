"""Collective Insights (Day 17): read a database's pool and print the evidence brief.

Run: uv run python scripts/collective.py [--db data/simulated.db] [--json out.json]
     (make the simulated pool first: uv run python scripts/simulate.py)
"""

import argparse
from pathlib import Path

from paycheck.auditor import load_rate_cards
from paycheck.collective import brief, insights
from paycheck.config import settings
from paycheck.memory import Memory

parser = argparse.ArgumentParser()
parser.add_argument("--db", type=Path, default=Path(__file__).resolve().parent.parent / "data" / "simulated.db")
parser.add_argument("--json", type=Path, help="also write the report as JSON (for the dashboard)")
args = parser.parse_args()

if not args.db.exists():
    raise SystemExit(f"{args.db} doesn't exist. Run scripts/simulate.py first, or pass --db data/paycheck.db.")
report = insights(Memory(args.db).pool(), load_rate_cards(), settings.fuel_cost_per_km)
print(brief(report))
if args.json:
    args.json.write_text(report.model_dump_json(indent=2))
    print(f"\nWrote {args.json}")
