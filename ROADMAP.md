# PayCheck — Day-by-Day Roadmap

Nebius x NVIDIA Global AI Hackathon · Track: Best Apps and Agents
**Deadline: Oct 30, 2026, 10:00am PDT** — aim to submit by Oct 28.

**Scope: food + grocery (quick-commerce) delivery** — Swiggy, Zomato, Blinkit, Zepto, Instamart. Uber/Rapido are secondary (subscription model, published fare splits).

Rule: one day per session. Finish the day, tick it, stop. Continue only when told.

**Not a hackathon entry any more (decided 2026-10-03).** PayCheck continues as a personal/portfolio project: no Nebius requirement, no Devpost submission. Dev and demo stay on NVIDIA build (any OpenAI-compatible provider works via `.env`).

**Compressed plan: finish by Oct 10, about two days per session.**
Oct 4: Days 13 + 14 (done Oct 5, a day late) · Oct 5: Days 16 + 17 (done Oct 6, a day late) · Oct 6: Days 18 + 19 (done Oct 6, with 16 + 17: back on plan) · Oct 7: Day 20 (deploy + phone tests; still open: waits on the Meta account and a phone session) · Oct 8: Days 21 + 22 (done Oct 8) · Oct 9: Day 23 (demo video; script done Oct 8, recording left to the user) · Oct 10: Day 24 (portfolio write-up, final review; done Oct 8). Day 15 is folded into the others; Day 25 isn't needed.

## Week 1 — Foundation: screenshot in → underpayment out
- [x] **Day 1** — Repo setup (Python/FastAPI, git, MIT license, README stub, .env). Verify Nebius Token Factory + Nemotron model IDs with a "hello" call. Define data schemas (Order, Payout, Deduction, Incentive).
  - ✅ Hello call works (via NVIDIA build API for now; Nebius switch scheduled Day 20)
- [x] **Day 2** — Create 5–10 realistic mock payout screenshots (or use real blurred ones). Build **Evidence agent**: screenshot → structured JSON via Nemotron VL.
  - ✅ Live run done on NVIDIA build (Nemotron 3 Nano Omni): 2/7 screens perfect, blurry screen hallucinated. 19 tests.
- [x] **Day 3** — Evidence agent accuracy pass: confirm-with-user step, handle bad/blurry images, tests. Known issues from Day 2 live run:
  - ✅ Nemotron 91.8% → 97.6%, blurry screen refused (sharpness guard). All issues below fixed in code; 43 tests. Bonus misread remains but is flagged by the net-mismatch and two-read warnings.
  - **Blurry image → hallucinated full statement** (2024 dates, ₹14,110) instead of "unknown" — needs a guard (image-quality pre-check and/or sanity checks: dates near today, net vs line items)
  - `order_earnings` misses extra lines (tips, long-distance pay) → hid the Instamart ₹80 gap. Consider extracting every line item and letting code do the sums
  - Deduction `reason` dropped → can't tell explained vs unexplained deductions
  - Bonus `paid_amount` read as ₹600 in one run, ₹0 in another → non-deterministic even at temperature 0; consider 2 reads + compare
  - `order_id` keeps "#" prefix → normalize
  - Build a proper accuracy script (per-field score vs ground truth) ✅ `scripts/score_evidence.py`. Model comparison done Sep 24 (see README)
  - All 4 models copy the "Adjustment" label into `reason` → add a separate `label` field so unexplained deductions stay unexplained
  - Local Qwen adds `Z` (UTC) to IST times → treat screen times as Asia/Kolkata
- [x] **Day 4** — **Auditor** (deterministic Python): rate card config, expected vs actual pay, discrepancy types. Classify each finding as `rule_violation` (paid below platform's own rules → Advocate) or `rule_change` (legal but worse rates/batching → Collective). Unit tests.
  - ✅ `auditor.py` + `data/rate_cards.json` (illustrative cards, dated so rate changes are visible). 7 finding kinds. All 7 readable mocks give exactly their planted issue; clean Zepto gives none. 71 tests.
- [x] **Day 5** — Auditor explanation layer (Nemotron turns numbers into plain-language report). End-to-end CLI: image → report.
  - ✅ `explainer.py`: model explains the findings; every ₹ in its reply must come from the audit, else a fixed template is used. `scripts/check_pay.py`: screenshot → confirm → audit → report, any language. All 7 mocks correct (English + Hindi checked). 96 tests.

## Week 2 — Agents that act
- [x] **Day 6** — **Orchestrator**: routes messages to agents, per-worker memory (SQLite).
  - ✅ `orchestrator.py` (keyword routing: screenshot / yes / no / history / language / help) + `memory.py` (SQLite: language, pending read, audits, advocate/collective queue, duplicate payouts counted once). `scripts/chat.py` terminal chat. 131 tests.
- [x] **Day 7** — **Rights Researcher** (Tavily): rate cards, incentive terms, state gig-worker laws, grievance channels. Cache results.
  - ✅ `researcher.py`: DuckDuckGo + Jina Reader (no key; Tavily used if a key is set), Nemotron turns pages into facts, and code checks each fact's URL, word-for-word quote and numbers. Rates are unverified candidates, never auto-added to `rate_cards.json`. 7-day SQLite cache. `scripts/research.py --demo`. 179 tests.
- [x] **Day 8** — **Advocate**: appeal drafts, human-approval gate. Karnataka escalation ladder: in-app support → IDRC complaint (track 14-day response / 45-day resolution deadlines) → Welfare Board petition.
  - ✅ `advocate.py`: ladder as sourced data (`data/escalation/karnataka.json`); the notified Rules add a **7-working-day window to complain to the IDRC**, then an Action Taken Report in 14 working days and a final order in 45 days. Model writes only the complaint body (₹ amounts checked, template fallback); law, deadlines and requests come from the ladder. Chat: APPEAL → draft → SEND (never YES) → STATUS / ESCALATE. Also Day 7 follow-up: rate candidates reject ranges, estimates and wrong units; sources ranked official > news > other. 248 tests.
- [x] **Day 9** — Multilingual, voice-first: **Hindi first**, then Bengali + Kannada. Voice note → text (ASR) and text → voice reply (TTS).
  - ✅ `i18n.py`: every fixed line hand-translated to Hindi, Bengali and Kannada (not model-translated at run time: they carry amounts, dates and reply words), with dates in each language. Keywords in all four languages and scripts; a yes-word next to a no-word asks again. Writing or speaking in another script switches the language. `voice.py`: Whisper on Groq (Nemotron Omni wrote Hindi in Latin letters), with the worker's language as a hint after a live run heard "भेजो" as Korean; replies spoken with the Mac's Hindi/Bengali/Kannada voices. Complaints stay English. 399 tests.
- [x] **Day 10** — Integration + tests for full agent pipeline. Buffer for slippage.
  - ✅ `tests/test_pipeline.py`: real mock PNGs through the real Evidence agent (only the model faked) → YES → audit → APPEAL → SEND → server restart → STATUS → ESCALATE, two riders kept apart, a Hindi rider. **Rate-card fix #1**: new `rate_card` screen type. The worker's own app rate card is read, confirmed with YES and saved per worker; their audits use it instead of the illustrative card (source set by code, never the model). New mock `swiggy_rate_card` (live Nemotron read: perfect). Accuracy rerun 96.7% (89/92), misses are known run-to-run noise. 428 tests.

## Week 3 — Worker-facing product
- [x] **Day 11** — **WhatsApp bot** (Meta WhatsApp Cloud API, free test number for dev/demo): send screenshots/voice, receive report, approve appeal. Keep a channel-agnostic message layer.
  - ✅ `channel.py` (any chat app: download media → Orchestrator → split reply → voice note) + `whatsapp.py` (Cloud API: webhook parsing, media fetch, send text/audio) + `/whatsapp` webhook in `main.py`: Meta signature checked on every call, answers at once and works in the background, redeliveries dropped by message id, "try again" in the worker's language on any failure. Tested against a mocked Graph API and a real local server. 457 tests. **Live test on a real phone still needs the Meta developer account** (README → WhatsApp).
- [x] **Day 12** — GPS shift-logger PWA (worker's own trips, consent screen).
  - ✅ `/shift` PWA (Hindi, Bengali, Kannada, English): consent screen first, then the rider taps accepted → at restaurant → picked up → delivered per order while GPS logs. Offline queue, service worker, screen kept awake. `gps.py` turns the taps and points into **pickup km, drop km and waiting minutes** per order, erring low (accuracy filter, jump filter, jitter floor, holes flagged as incomplete, minutes rounded down). `shift.py` API: private link from the bot (**TRIPS**, secret in the #fragment, only its hash stored), server refuses GPS without consent, "Stop sharing" deletes everything. 495 tests. **Not yet tried on a real phone** (needs the https tunnel, same as WhatsApp).
- [x] **Day 13** — Auditor uses GPS distance vs paid distance + waiting time.
  - ✅ (done Oct 5) `match_trip`: order number, else a unique trip delivered within 5 min. New findings **km_undercounted** and **wait_undercounted**, from complete legs only, beyond a margin for route differences (0.5 km and 10%) and tapping (2 min). They claim only what the GPS adds on top of the screen's own shortfall, never twice. Confirmed orders are now stored (the Coach needs their pay). 512 tests.
- [x] **Day 14** — **Coach agent**: net ₹/hour after fuel, by slot & zone. **Social-security day counter** (90 days one aggregator / 120 across all) + e-Shram registration nudge.
  - ✅ (done Oct 5) `coach.py`: **EARNINGS** → net ₹/hour after fuel (`FUEL_COST_PER_KM`, ₹2.50) by time slot and pickup area (`data/zones/bengaluru.json`). Each order counts the time since the previous delivery. Orders without a pay screenshot are counted, not guessed. **DAYS** → days per app this financial year vs 90/120, sourced rules in `data/social_security.json`, e-Shram nudge (eshram.gov.in, 14434). All replies in Hindi, Bengali and Kannada. 555 tests.
- [ ] **Day 15** — Buffer / bug fixes / polish bot UX.

## Week 4 — Collective power + dashboard
- [x] **Day 16** — Simulated dataset: ~200 riders, realistic pay patterns incl. hidden underpayment.
  - ✅ (done Oct 6) `simulate.py`: 200 Bengaluru riders, 12 weeks (6 Jul – 27 Sep), ~171k orders, each through the **real Auditor** (with the trip the phone would log for the 3 in 4 who use the shift logger). Seeded. Four planted issues with ground truth: Swiggy caps the wait at 10 min in Koramangala + HSR from 17 Aug (only GPS shows it), Zomato's map undercounts km in Whitefield + Marathahalli, Zepto pays below its minimum from 7 Sep, and 2% background noise. The Auditor claims 53–100% of what was really taken, never more. `scripts/simulate.py` → `data/simulated.db`.
- [x] **Day 17** — **Collective Insights agent**: anonymized aggregation, pattern detection; turns `rule_change` findings into zone-level evidence (e.g. "₹/hour down 18% since rate change").
  - ✅ (done Oct 6) `collective.py`: an anonymised pool (salted hash per rider, area + day + time slot only, no ids or coordinates; nothing shown for fewer than **5 riders**). **Rate changes:** net ₹/hour after fuel 28 days before vs after a new card, same riders on both sides, per area (Blinkit's illustrative cut: ₹79 → ₹49/h, −38%). **Patterns:** a violation concentrated in an area (≥5% of checks, ≥2× the rest of the platform), or platform-wide, with the week it started. Finds exactly the four planted patterns with the right start weeks, not the noise. `brief()` writes the evidence in plain English; `scripts/collective.py [--json]`. Every confirmed audit now joins the pool (collective queue → `pooled`); `Memory.leave_pool()` takes a worker's out. 574 tests.
- [x] **Day 18** — Next.js dashboard: worker view (audits, appeals).
  - ✅ (done Oct 6) `dashboard/` (Next.js 16, no UI kit). `/me`: the rider's own page from a private link (**PAGE** in the bot, secret in the #fragment, only its hash stored, separate from the shift link): amount owed as a fare meter, each complaint's ladder as a route, deadline dates, every check. In Hindi, Bengali and Kannada (hand-translated); the finding details and the complaint stay English. API in `src/paycheck/dashboard.py` (`/api/me`), CORS for the dashboard's origin only.
- [x] **Day 19** — Dashboard: collective map + live "agents thinking" view for the demo.
  - ✅ (done Oct 6) `/collective` (public: anonymised, k ≥ 5): Bengaluru areas as a transit-style schematic (stop size = riders, green = net ₹/hour, ▲ = pattern; no map tiles), the patterns with here-vs-elsewhere bars and start week, a before/after dumbbell per area for the Blinkit cut, and the evidence brief to copy. `/live` (operator token): a demo chat that runs the real agents on mock screens, beside every agent's step streamed as server-sent events (`trace.py`: in-memory, salted rider tags, no ids). Checked in a real browser at desktop and phone width. 590 tests.
- [ ] **Day 20** — Deploy (backend + dashboard), secrets, smoke test on a real phone (WhatsApp live test + GPS shift logger).

## Week 5 — Ship
- [x] **Day 21** — Hardening: error states, privacy (PII redaction), rate limits.
  - ✅ Personal numbers masked in the live view and all logs (`redact.py`); per-worker, per-kind and per-address rate limits (`limits.py`); workers handled in parallel with per-worker ordering (thread-safe `Memory`, WAL); webhook survives bad bodies and odd messages; size caps; LLM timeouts; translated error + retry on `/me`. 590 → 625 tests.
- [x] **Day 22** — README, architecture diagram, setup guide, license check.
  - ✅ README rewritten as a portfolio project with a Mermaid architecture diagram and a privacy/limits section; `docs/SETUP.md` (zero-key start → models → voice → dashboard → real phone → deploy, every env var); `docs/THIRD_PARTY.md` (all dependency licenses MIT-compatible; LGPL sharp-libvips and CC-BY caniuse-lite explained). MIT license fields added to `pyproject.toml` and `dashboard/package.json`.
- [ ] **Day 23** — Demo script + record 3-min video. Story: Hindi-speaking migrant rider in **Bengaluru**, Swiggy + Blinkit, escalates via Karnataka IDRC.
  - ✅ Script done (Oct 8): `docs/DEMO.md` (3-minute shot list with narration, setup checklist, phone and voice variants), `scripts/demo.py` + `src/paycheck/demo.py` (the story through the real agents on a pinned clock, Enter between beats, `--offline`, `--voice`, `--db`), `DEMO_TODAY` so the dashboard's dates match. 625 → 629 tests. **Recording the video is left to the user.**
- [x] **Day 24** — Portfolio write-up (README story, screenshots), final review. ~~Devpost submit~~ (no longer entering).
  - ✅ Done Oct 8, two days early. README: the rider's story, three dashboard screenshots (`docs/screenshots/`, taken from the production build with the demo rider and a pinned date), "What's worth a look" (the decisions, with links) and "What isn't done". Final review: dashboard tsc + eslint + build clean, 629 tests, no secrets, phone numbers or databases tracked, every relative link and anchor in the docs resolves.
- [ ] **Day 25** — ~~Reserve buffer day~~ not needed.

## Needed from team
- ~~Nebius Token Factory account~~ Not needed: no longer entering the hackathon. Staying on the NVIDIA build.nvidia.com free key.
- ~~Tavily API key (by Day 7)~~ Not needed: Day 7 uses DuckDuckGo + Jina Reader (no key). Tavily stays optional
- Meta developer account + WhatsApp Cloud API test number (by Day 11). Business verification is only needed later, for going live beyond test recipients
- 2–3 real payout screenshots, blurred (by Day 2) — optional but strong
- Talk to 3–5 real riders for quotes (any time before Day 23)
