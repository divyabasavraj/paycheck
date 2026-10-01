# PayCheck — Day-by-Day Roadmap

Nebius x NVIDIA Global AI Hackathon · Track: Best Apps and Agents
**Deadline: Oct 30, 2026, 10:00am PDT** — aim to submit by Oct 28.

**Scope: food + grocery (quick-commerce) delivery** — Swiggy, Zomato, Blinkit, Zepto, Instamart. Uber/Rapido are secondary (subscription model, published fare splits).

Rule: one day per session. Finish the day, tick it, stop. Continue only when told.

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
- [ ] **Day 12** — GPS shift-logger PWA (worker's own trips, consent screen).
- [ ] **Day 13** — Auditor uses GPS distance vs paid distance + waiting time.
- [ ] **Day 14** — **Coach agent**: net ₹/hour after fuel, by slot & zone. **Social-security day counter** (90 days one aggregator / 120 across all) + e-Shram registration nudge.
- [ ] **Day 15** — Buffer / bug fixes / polish bot UX.

## Week 4 — Collective power + dashboard
- [ ] **Day 16** — Simulated dataset: ~200 riders, realistic pay patterns incl. hidden underpayment.
- [ ] **Day 17** — **Collective Insights agent**: anonymized aggregation, pattern detection; turns `rule_change` findings into zone-level evidence (e.g. "₹/hour down 18% since rate change").
- [ ] **Day 18** — Next.js dashboard: worker view (audits, appeals).
- [ ] **Day 19** — Dashboard: collective map + live "agents thinking" view for the demo.
- [ ] **Day 20** — **Switch LLM calls from NVIDIA build (dev) to Nebius Token Factory — REQUIRED by hackathon rules** (card + promo credits). Deploy (backend + dashboard), secrets, smoke test on real phone.

## Week 5 — Ship
- [ ] **Day 21** — Hardening: error states, privacy (PII redaction), rate limits.
- [ ] **Day 22** — README, architecture diagram, setup guide, license check.
- [ ] **Day 23** — Demo script + record 3-min video. Story: Hindi-speaking migrant rider in **Bengaluru**, Swiggy + Blinkit, escalates via Karnataka IDRC.
- [ ] **Day 24** — Devpost write-up, screenshots, final review, **submit**.
- [ ] **Day 25** — Reserve buffer day (before Oct 30).

## Needed from team
- Nebius Token Factory account (needs a card; redeem `NEBIUS-DEVPOST-GLOBAL26` + Builders Program credits) — **by Day 20 at latest**. Dev currently uses NVIDIA build.nvidia.com free key.
- ~~Tavily API key (by Day 7)~~ Not needed: Day 7 uses DuckDuckGo + Jina Reader (no key). Tavily stays optional
- Meta developer account + WhatsApp Cloud API test number (by Day 11). Business verification is only needed later, for going live beyond test recipients
- 2–3 real payout screenshots, blurred (by Day 2) — optional but strong
- Talk to 3–5 real riders for quotes (any time before Day 23)
