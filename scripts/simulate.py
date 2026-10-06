"""Make a simulated city of riders (Day 16) and put its audits in a database's Collective pool.

Every order goes through the real Auditor. Prints what was planted (the ground truth) and what
the Auditor recovered of it, then saves the pool for scripts/collective.py and the dashboard.

Run: uv run python scripts/simulate.py [--riders 200] [--seed 16] [--db data/simulated.db]
"""

import argparse
from decimal import Decimal
from pathlib import Path

from paycheck.evidence import rupees
from paycheck.memory import Memory
from paycheck.simulate import simulate

parser = argparse.ArgumentParser()
parser.add_argument("--riders", type=int, default=200)
parser.add_argument("--seed", type=int, default=16)
parser.add_argument("--db", type=Path, default=Path(__file__).resolve().parent.parent / "data" / "simulated.db")
args = parser.parse_args()

sim = simulate(riders=args.riders, seed=args.seed)
gps = sum(r.gps for r in sim.riders)
print(f"{len(sim.riders)} riders ({gps} use the shift logger), {sim.orders} orders audited.\n")
print("Planted (ground truth) → what the Auditor claimed for that kind of finding:")
for p in sim.planted:
    claimed = sum((f.amount or Decimal("0") for c in sim.pool if c.platform == p.platform
                   for f in c.flags if f.kind == p.kind), Decimal("0"))
    where = ", ".join(p.zones) if p.zones else "all areas"
    since = f"from {p.since}" if p.since else "all period"
    print(f"• {p.name} ({where}, {since}): {p.orders} orders, {p.riders} riders, {rupees(p.taken)} taken "
          f"→ {rupees(claimed)} claimed")

args.db.unlink(missing_ok=True)
memory = Memory(args.db)
memory.add_to_pool(sim.pool)
print(f"\nSaved {len(sim.pool)} contributions to {args.db}. Next: uv run python scripts/collective.py --db {args.db}")
