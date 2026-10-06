# PayCheck dashboard

A Next.js view of the PayCheck API (`src/paycheck/dashboard.py`). It holds no data of its own.

| Page | For | Access |
|---|---|---|
| `/me` | a rider: their checks, what they're owed, complaint dates, in their language | the private link the bot sends for **PAGE** (secret in the `#fragment`) |
| `/collective` | unions, the Welfare Board, the press: patterns across riders, the rate-cut map | public; anonymised, nothing about fewer than 5 riders |
| `/live` | the operator / demo: a demo chat beside every agent's steps, live | `DASHBOARD_TOKEN` |

Run it next to the API:

```bash
# in the repo root
uv run python scripts/simulate.py                 # the simulated city for /collective
uv run uvicorn paycheck.main:app --port 8000      # with DASHBOARD_TOKEN and COLLECTIVE_DB in .env

# here
cp .env.example .env.local                        # NEXT_PUBLIC_PAYCHECK_API=http://localhost:8000
npm install
npm run dev                                       # http://localhost:3000
```

Checks: `npx tsc --noEmit`, `npm run lint`, `npm run build`.
