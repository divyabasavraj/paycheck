# PayCheck — Project Log

A day-by-day record of what was built, **why** each decision was made, and the concepts behind it. It's written so you can explain every part of this project in an interview.

**How to use this for interview prep:** for each day, first read "What changed". Then close the file and try to answer the "Interview questions" out loud. Open the answers only after you've tried.

---

## The project in 30 seconds (your elevator pitch)

> India has millions of gig delivery riders on Swiggy, Zomato, Blinkit, Zepto, Rapido and Uber. Their pay is decided by an opaque algorithm, and when they're underpaid they have no easy way to prove it. PayCheck is a multi-agent AI "union rep". A rider uploads payout screenshots, voice notes or GPS trips. The agents extract the numbers, check the pay with deterministic math, explain any underpayment in the rider's language, research their rights, and draft an appeal that the rider approves before it's sent. It runs on Nebius Token Factory using NVIDIA Nemotron open models.

**Hackathon:** Nebius x NVIDIA Global AI Hackathon, track "Best Apps and Agents". Deadline Oct 30, 2026.

---

## Day 0 — Idea validation and planning (Sep 23, 2026)

### What happened
- We brainstormed several ideas and **checked each one against existing products** before committing:
  | Idea | Verdict | Why rejected |
  |---|---|---|
  | WhatsApp bookkeeping for small shops | ❌ | Already solved (Munimji, HelloBooks) |
  | Government scheme finder | ❌ | Already solved (myScheme, a government portal) |
  | Scam-call guard for elderly people | ❌ | Already solved (Google Pixel's built-in scam detection) |
  | **Gig-worker pay auditor (PayCheck)** | ✅ | The closest tools are US-only (MIT's Shipt Calculator, Driver's Seat, Gridwise) and only *track* pay. None of them *act* (appeal) or support Indian languages. |
- **Demand signal:** Indian delivery workers have held large strikes over pay, and union audits have documented systematic underpayment.
- We wrote a 25-day plan in `ROADMAP.md`, with one "day" of work per session.

### Key decisions and why
1. **Differentiate on "act, not just track".** The competitors show dashboards. PayCheck drafts appeals and researches rights. That makes it an *agent* product, which fits the hackathon track.
2. **India-first and multilingual.** No existing tool covers this.
3. **Three safety principles, fixed from the start:**
   - *The LLM never does pay math.* LLMs make arithmetic mistakes, and a single wrong rupee destroys trust. All math lives in deterministic Python.
   - *A human approves every appeal.* The agent drafts; the rider decides.
   - *Only worker-uploaded data, no scraping.* Scraping platforms is legally risky and against their terms of service.

### Interview questions
<details><summary>Q: How did you choose this project?</summary>
I generated several ideas and ran competitive research on each. I dropped every idea where a strong product already existed. PayCheck had a clear gap: existing tools are US-only and passive. There was also real demand, from the strikes and the union audits.
</details>

<details><summary>Q: Why not let the LLM calculate pay?</summary>
LLMs predict tokens. They don't reliably execute arithmetic, and a wrong result looks just as confident as a right one. For money, the result has to be exact and reproducible, so the LLM only extracts and explains while Python computes. This pattern is often called "LLM for language, code for logic".
</details>

---

## Day 1 — Repo setup, Nebius connection, data schemas (Sep 24, 2026)

### What changed (files)
| File | Purpose |
|---|---|
| `pyproject.toml` | Project metadata and dependencies, managed by **uv** |
| `.python-version` | Pins Python 3.12 |
| `src/paycheck/__init__.py` | Makes `paycheck` a Python package (the "src layout") |
| `src/paycheck/schemas.py` | **Core data models:** `Order`, `Payout`, `Deduction`, `Incentive`, `Platform`, `DeductionType` |
| `src/paycheck/config.py` | Settings loaded from environment variables or the `.env` file |
| `src/paycheck/llm.py` | Client for Nebius Token Factory, with a `chat()` helper |
| `src/paycheck/main.py` | FastAPI app with a `/health` endpoint |
| `scripts/hello_nebius.py` | Lists the Nemotron models available and sends a test prompt |
| `tests/test_schemas.py` | 8 tests for the schemas |
| `tests/test_app.py` | 1 test for `/health` |
| `.env.example` / `.env` | Template for secrets and the real secrets file (`.env` is **gitignored**) |
| `.gitignore`, `LICENSE` (MIT), `README.md` | Repo hygiene. The hackathon requires a public open-source repo. |

**Result:** 9/9 tests passing. The Nebius hello call is ready but waiting for an API key.

### Commands used
```bash
git init
uv init --lib --name paycheck --python 3.12   # create project with src/ layout
uv add fastapi 'uvicorn[standard]' openai pydantic pydantic-settings
uv add --dev pytest httpx                     # dev-only deps (not shipped)
uv run pytest -q                              # run tests inside the project venv
uv run python scripts/hello_nebius.py
uv run uvicorn paycheck.main:app --reload     # start the API server
```

### Concepts and decisions explained

**1. uv (package manager)**
uv is a fast Python package and project manager written in Rust. It replaces pip, venv and pip-tools. `uv add` updates `pyproject.toml` and writes a **lockfile** (`uv.lock`), which pins exact versions so every machine installs the same thing (reproducible builds). `uv run` runs a command inside the project's virtual environment automatically.

**2. The src layout (`src/paycheck/`)**
The code lives under `src/` rather than at the repo root. Tests then have to import the *installed* package, not whatever file happens to sit in the current folder. This catches packaging bugs early.

**3. Why `Decimal` for money, not `float`**
Floats are binary approximations: `0.1 + 0.2 == 0.30000000000000004`. Across thousands of orders these tiny errors add up, and a pay auditor that is off by paise loses credibility. `Decimal` does exact base-10 arithmetic. *This is a classic interview question.*

**4. Pydantic models**
Pydantic validates data at runtime using type hints. If the Evidence agent (an LLM) returns `"base_pay": "-5"`, Pydantic rejects it. **This is the guardrail between an unreliable LLM and our deterministic code.** Features used:
- `Field(ge=0)`: value must be ≥ 0. Negative money or distance is rejected.
- `Annotated[Decimal, BeforeValidator(_parse_money), ...]`: a reusable `Money` type. The *before*-validator cleans OCR text like `"₹1,250.00"` → `1250.00` before type checking runs.
- `@computed_field`: derived values (`total_pay`, `shortfall`, `computed_net`) are calculated from the data rather than stored. They can't drift out of sync, and they show up when the model is serialized to JSON.
- `@model_validator(mode="after")`: a check that spans several fields (`period_end` must not come before `period_start`).

**5. `StrEnum` for `Platform` and `DeductionType`**
It restricts values to a known set, so a typo like `"swigy"` fails validation. It still serializes as a plain string in JSON.

**6. How the schema models the domain**
- `Order`: one delivery. Its pay is broken into components (base, distance, wait, surge, tip), because underpayment usually hides in one specific component, such as unpaid waiting time.
- `Incentive`: "complete 40 orders, get ₹600". `shortfall` = promised − paid, **but only if the target was met.** This catches the common complaint "I hit my target but didn't get the bonus."
- `Deduction`: fees, penalties, and COD (cash on delivery) cash that is netted out of the payout.
- `Payout`: a weekly statement. `reported_net` is what the platform says it paid. `computed_net` is what our own math says. **The gap between them is the core audit signal.**

**7. Test-driven development (TDD)**
The tests were written *first*, then run to confirm they failed (the module didn't exist yet), then the code was written until they passed. This proves the tests actually test something and that the design was driven by the behavior we need.

**8. Nebius Token Factory is OpenAI-compatible**
Nebius exposes the same API shape as OpenAI, so we use the official `openai` Python SDK and just change the `base_url` to `https://api.tokenfactory.nebius.com/v1/`. Benefit: no vendor-specific SDK, and switching providers or models is a config change.

**9. Configuration with pydantic-settings and `.env`**
Secrets (API keys) are never hard-coded or committed. `Settings` reads from environment variables or `.env`; `.env` is gitignored; `.env.example` shows teammates which keys they need. This is the "12-factor app" config principle: config lives in the environment, not in the code.

**10. Verify instead of assume**
The hello script *lists the live models* and checks that our configured model ID exists, rather than trusting documentation or a web search. Model IDs change often, and this turns a confusing 404 into a clear error message. The same idea applies to `get_client()`: it fails fast with a readable error when the key is missing.

**11. A `/health` endpoint**
It's standard for any deployed service. Load balancers and uptime monitors call it to check the app is alive. It also reports whether Nebius is configured, without exposing the key.

### Interview questions
<details><summary>Q: Why Decimal instead of float for money?</summary>
Floats can't represent many decimal fractions exactly (0.1 + 0.2 ≠ 0.3), so errors accumulate. Decimal does exact base-10 arithmetic, which financial calculations need. In a database I'd similarly use NUMERIC, or store integer paise.
</details>

<details><summary>Q: How do you stop an LLM's output from corrupting your system?</summary>
I validate it against a strict schema (Pydantic). Types, ranges (no negative money) and relationships between fields (date ordering) are enforced. Invalid output is rejected or sent back for correction rather than flowing into the calculations. The LLM is treated as an untrusted input source.
</details>

<details><summary>Q: What's a computed field and why use one here?</summary>
It's a value derived from other fields every time it's read, rather than stored separately. Totals like `total_pay` can therefore never disagree with their components. Storing them separately would allow inconsistent data.
</details>

<details><summary>Q: How do you manage secrets?</summary>
They go in environment variables loaded via a gitignored `.env` file locally, with a committed `.env.example` template. In production they'd come from the hosting platform's secret manager. They are never committed to git.
</details>

<details><summary>Q: Why use the OpenAI SDK if you're not using OpenAI?</summary>
Nebius Token Factory implements the OpenAI-compatible API, and many providers do. Using the standard SDK means less custom code, and swapping providers or models only needs a config change.
</details>

<details><summary>Q: Walk me through your project structure.</summary>
It uses the src layout. `schemas.py` holds the shared data contract every agent speaks, `config.py` handles settings, `llm.py` is a thin client wrapper, `main.py` is the FastAPI entry point, `scripts/` holds one-off tools, and `tests/` uses pytest. Dependencies are managed by uv with a lockfile for reproducibility.
</details>

<details><summary>Q: What is TDD and did you actually use it?</summary>
Yes. For the schemas I wrote 8 tests first, including edge cases: negative money is rejected, the ₹ string is parsed, an incentive shortfall only counts when the target was met, and date ordering is checked. I ran them to see them fail, then wrote the code until they passed.
</details>

### Open items carried forward
- [ ] Add `NEBIUS_API_KEY` to `.env` and run `scripts/hello_nebius.py` to confirm the Nemotron model IDs.
- [ ] Pick the vision model (`NEMOTRON_VL_MODEL`) from the live list, needed for Day 2.
- [ ] Make the first git commit.

---

## India market research (Sep 24, 2026, between Day 1 and Day 2)

### What changed
- Added `docs/INDIA_MARKET.md`: a sourced brief on who riders are, what they complain about, the laws, and 10 design implications.

### Key learnings (memorise these numbers)
- **12M** gig workers in India (FY25). The average delivery rider is **28**, **50% are migrants**, and <1% are women.
- **₹27.8k gross → ₹18.8k net** a month. Costs are 32%. **62 hrs/week → ₹75/hour net.**
- **Code on Social Security** has been in force since 21 Nov 2025. Rules (May 2026): **90 days with one aggregator or 120 across several** to qualify for benefits.
- **Karnataka Act 2025:** weekly pay, deductions must be explained, 14 days' notice before contract changes, and **IDRC** grievances (respond in 14 days, resolve in 45) → Welfare Board. Platforms challenged it in the HC, but the **HC refused a stay**.

### The big product insight
"Underpayment" comes in two kinds:
1. **Paid less than the platform's own rules.** An individual, provable claim → the Advocate drafts an appeal.
2. **Paid by the rules, but the rules got worse** (rate cuts, batching). A collective issue → Collective Insights builds evidence for unions and the welfare board.

### Interview questions
<details><summary>Q: Who is your user and how do you know?</summary>
A 28-year-old male delivery rider, often a migrant, working about 62 hours a week for about ₹75 an hour net after fuel, with no emergency savings. This comes from IDinsight's survey of 2,547 riders and the Fairwork India ratings, and I plan to validate it with rider interviews.
</details>

<details><summary>Q: Why would an appeal work? Can't platforms just ignore it?</summary>
In Karnataka, platforms are legally required to run an Internal Dispute Resolution Committee. It must respond within 14 days and resolve within 45, with escalation to a state Welfare Board whose decision is final. PayCheck turns a vague complaint into a structured, evidence-backed grievance and tracks those deadlines. For rate cuts, which aren't individual errors, we aggregate anonymised evidence instead.
</details>

<details><summary>Q: Doesn't Swiggy already show riders their earnings? Why do they need you?</summary>
Yes, and that's our input, not our competition. Platform apps show earnings, but the party that pays can't be the party that audits the pay. PayCheck adds four things the apps can't: an independent check against the platform's own rules, a view across all the apps a rider works on (they average about 1.7), appeals drafted in the rider's language with deadlines tracked, and anonymised evidence across riders about rate cuts. Unions do some of this by hand in WhatsApp groups; we automate it and give them data.
</details>

<details><summary>Q: Why India-specific? Couldn't you just localise a US tool?</summary>
The problems are different. Indian riders deal with per-order rate cuts, batching, incentive targets, multi-apping and COD cash deductions. They speak many languages, and half are migrants. They use WhatsApp rather than standalone apps. The legal hooks are state-specific (Karnataka's IDRC and the central 90/120-day eligibility rule). A translated US tool would miss all of that.
</details>

---

## Decisions: WhatsApp channel + India-first roadmap changes (Sep 24, 2026)

### What changed
- **Scope narrowed to food and grocery delivery** (Swiggy, Zomato, Blinkit, Zepto, Instamart). Why: Uber and Rapido moved to subscriptions with published fare splits, so underpayment per trip matters less there. Delivery is where the rate cuts, batching and incentive disputes happen. Added `INSTAMART` to the `Platform` enum. Uber and Rapido stay in the enum because riders often work on several apps.
- **WhatsApp is the only channel for riders** (replaces Telegram). WhatsApp is the default messaging app in India, so riders don't install anything, and they already coordinate in WhatsApp groups.
- Changes added to `ROADMAP.md`:
  - **Day 4:** the Auditor labels each finding `rule_violation` (paid below the platform's own rules → Advocate) or `rule_change` (legal but worse rates → Collective).
  - **Day 8:** the Advocate follows Karnataka's ladder: in-app support → IDRC (track the 14/45-day deadlines) → Welfare Board.
  - **Day 9:** Hindi first, then Bengali and Kannada. Voice in (ASR) and voice out (TTS).
  - **Day 11:** a WhatsApp bot via the Meta WhatsApp Cloud API.
  - **Day 14:** a social-security day counter (90 days with one app, 120 across several) plus an e-Shram registration nudge.
  - **Day 17:** Collective Insights turns `rule_change` findings into zone-level evidence.
  - **Day 23:** the demo is set in Bengaluru.

### How WhatsApp works in PayCheck

**What the rider sees:** they save the PayCheck number, or tap a `wa.me` link forwarded in their WhatsApp groups, and chat with it like a person:
```
Rider:     [screenshot of weekly Swiggy payout]
Rider:     🎤 "Bhai, is hafte ₹600 ka bonus nahi aaya"
PayCheck:  Maine ye padha: 41 orders · ₹4,120 · Bonus ₹0. Kya ye sahi hai?
           [ ✅ Sahi hai ]  [ ✏️ Galat hai ]
Rider:     ✅ Sahi hai
PayCheck:  ⚠️ ₹600 bonus nahi mila — target 40 tha, aapne 41 kiye.
           Shikayat taiyaar hai.  [ 📄 Dekho ] [ 📨 Bhejo ] [ ❌ Mat bhejo ]
           🔊 (same message as a Hindi voice note)
```
- The ✅ step catches misread screenshots *before* any calculation runs.
- 📨 is the **human-approval gate**. Nothing is sent without that tap.

**Architecture:**
```
Rider's phone ──► WhatsApp servers (Meta)
                       │  webhook: HTTP POST with message JSON
                       ▼
              FastAPI  /webhook/whatsapp
                       │  media arrives as an ID → fetch the file from Meta's API
                       ▼
              Orchestrator → Evidence → Auditor → Advocate …
                       │  reply text + buttons
                       ▼
              POST to Graph API /{phone_number_id}/messages ──► Rider
```

### Concepts explained

**1. Webhooks (push vs pull)**
A webhook means *the other service calls you* when something happens. Meta sends an HTTP POST to our URL for every incoming message. The alternative, **polling** (asking "any new messages?" every few seconds), is wasteful and slow. Webhooks deliver in real time and do no work when nothing is happening.
- Our server needs a **public HTTPS URL**. During development a tunnel (`cloudflared` or `ngrok`) exposes the laptop's localhost to the internet.
- **Return 200 quickly.** If we're slow or fail, Meta **retries**, so we might receive the same message twice. The handler must be **idempotent**: we store each message ID and skip ones we've already processed. The slow LLM work runs in the background after we acknowledge the webhook.

**2. Webhook security**
- **Verification handshake:** when we register the URL, Meta sends a GET with `hub.verify_token` and `hub.challenge`. We check that the token matches our secret and echo the challenge back. This proves we own the URL.
- **Signature check:** every POST carries an `X-Hub-Signature-256` header. That's an **HMAC-SHA256** of the raw request body, keyed with our app secret. We compute the same HMAC and compare it using a **constant-time comparison** (`hmac.compare_digest`), which prevents timing attacks. If they don't match, anyone could be sending fake messages, so we reject the request.

**3. Media handling**
Images and voice notes arrive as a **media ID**, not the file. We call Meta's API to get a short-lived download URL, then fetch the file with our access token. Voice notes are `.ogg` (Opus codec) audio and go to speech-to-text.

**4. Interactive buttons**
WhatsApp "reply buttons" allow up to **3 per message**. When a rider taps one, it comes back to our webhook as a normal message with a button ID we chose, like `approve_appeal:123`. This is how the approval gate works without a separate app.

**5. The 24-hour customer-service window (cost)**
- Within **24 hours** of the rider's last message, replies are **free** and can be free-form.
- Outside that window, we can only send **pre-approved message templates**, at about ₹0.13 per "utility" message. We'll need templates for deadline follow-ups, e.g. *"Day 14: the IDRC hasn't replied, want to escalate?"*

**6. Channel-agnostic design**
The agents never touch WhatsApp directly. A thin adapter converts WhatsApp JSON into our own internal `IncomingMessage` and back again. Adding SMS, IVR or a web chat later means writing a new adapter, not changing the agents. This is the **adapter pattern** (sometimes called "ports and adapters", or hexagonal architecture).

**7. Limits we designed around**
- The **test number** reaches at most 5 approved recipient phones. That's enough for the hackathon. **Meta business verification** is only needed to go live to everyone.
- We **can't post into Swiggy or Zomato's in-app support chat**. After approval we either give the rider the text to paste, or, for an IDRC complaint, email or submit it on the rider's behalf.

### Interview questions
<details><summary>Q: Why WhatsApp instead of building an app?</summary>
My users are riders on budget Android phones with prepaid data. Most already use WhatsApp daily, and they already coordinate in WhatsApp groups. An app would need an install, storage space and trust. A WhatsApp number needs none of that, and a link forwarded in a rider group is free distribution. Cost is low too: replies within 24 hours of the rider's message are free.
</details>

<details><summary>Q: How do you know a webhook request really came from Meta?</summary>
Each request is signed. `X-Hub-Signature-256` is an HMAC-SHA256 of the raw body using our app secret. I recompute it and compare with `hmac.compare_digest`, a constant-time comparison, so response timing leaks nothing. There's also a one-time verify-token handshake when the webhook is registered.
</details>

<details><summary>Q: What happens if Meta sends the same webhook twice?</summary>
Webhooks are "at-least-once" delivery, so duplicates happen whenever we're slow or return an error. I make the handler idempotent by storing each message ID and ignoring repeats. I also return 200 immediately and do the slow LLM work in a background task, so Meta doesn't time out and retry.
</details>

<details><summary>Q: What's the difference between a webhook and polling?</summary>
Polling means the client repeatedly asks "anything new?". It's simple, but it wastes requests and adds delay. With a webhook, the server pushes an HTTP request to you when an event happens. It's real-time and efficient, but you need a public endpoint, security checks and duplicate handling.
</details>

<details><summary>Q: How would you add another channel, like SMS?</summary>
The agents only see an internal message format. Each channel is an adapter that translates its own format to and from ours, so SMS is a new adapter and no agent code changes. That's the adapter pattern, also called ports and adapters.
</details>

<details><summary>Q: How do you keep a human in the loop?</summary>
The Advocate only drafts. The appeal goes out only after the rider taps a "Send" button, which arrives as a webhook event with the appeal's ID. No approval event means nothing is sent. It's enforced in code, not left to the LLM's judgment.
</details>

---

## Day 2 — Mock screenshots + Evidence agent (Sep 24, 2026)

### What changed (files)
| File | Purpose |
|---|---|
| `src/paycheck/schemas.py` | **Split** `Payout` into `PayoutStatement` (what a screen shows) and `Payout` (a statement plus `worker_id`). Added `order_count` and `order_earnings` for weekly summary screens. Added `INSTAMART`. |
| `scripts/make_mock_screenshots.py` | Draws 8 phone-style payout screens with Pillow, each with a **ground-truth JSON** and a planted issue |
| `data/mock_screens/` | 5 weekly statements + 2 single-order screens + 1 blurry image, plus `manifest.json` |
| `src/paycheck/evidence.py` | **Evidence agent:** image → Nemotron vision model → JSON → validated `PayoutStatement` or `Order` |
| `scripts/extract.py` | Runs the Evidence agent on one image or on all the mock screens |
| `scripts/hello_nebius.py` | Now also lists the vision-capable models |
| `tests/test_evidence.py` | 7 tests using a **fake LLM client** (no API key or network needed) |
| `tests/test_schemas.py` | +2 tests for weekly summaries |

**Result:** 18/18 tests passing. The live run on Nebius is waiting for the API key and the choice of vision model (Nemotron Nano 2 VL is the likely pick; it's built for OCR).

### The mock screens (test data with known answers)
| Screen | Planted issue | What it should become later |
|---|---|---|
| `swiggy_weekly_missing_bonus` | 41/40 target met, but the ₹600 bonus was paid as ₹0 | `rule_violation` → appeal |
| `zomato_weekly_unexplained_deduction` | ₹150 "Adjustment" with no reason | `rule_violation` (Karnataka requires deductions to be explained) |
| `blinkit_weekly_rate_cut` | Paid correctly, but the rate was cut from ₹25 to ₹15 | `rule_change` → Collective, **not** an appeal |
| `zepto_weekly_clean` | Nothing wrong | **Control case.** The Auditor must find *no* issue. |
| `instamart_weekly_net_mismatch` | Items add up to ₹2,610 but ₹2,530 was paid | ₹80 gap → appeal |
| `swiggy_order_wait_unpaid` | 27-minute wait, ₹0 waiting pay | Depends on the rate card (Day 4) |
| `zomato_order_long_distance` | 9.2 km drop, no long-distance pay | Depends on the rate card (Day 4) |
| `swiggy_weekly_blurry` | Unreadable | The agent should ask for a clearer photo (Day 3) |

### Concepts and decisions explained

**1. Why the schema changed: design meets real data**
Day 1's `Payout` assumed we'd see every order. Drawing a realistic weekly screen showed that platforms show **totals** ("41 orders · ₹4,120"), not every order. So we split it:
- `PayoutStatement` = *what the screen says*. The Evidence agent produces this, and it doesn't know who the rider is.
- `Payout(PayoutStatement)` = the statement plus `worker_id`. The Orchestrator attaches the rider later.

This is **separation of concerns**: the agent that reads images shouldn't need to know about user accounts. It's also inheritance used well, because a Payout really *is* a statement with extra information.

**2. Ground truth / "golden" test data**
Each mock image has a JSON file saying exactly what it contains. That lets us **measure** the model's accuracy (Day 3) instead of eyeballing it. Each screen plants one specific issue, and one has none, so later we can test the Auditor for **false positives** (flagging problems that aren't there) as well as false negatives.

**3. Vision-language models (VLMs) and how images are sent**
A VLM takes an image plus text and replies in text. Through the OpenAI-compatible API, the image goes inside the message as a **base64 data URL**: `data:image/png;base64,iVBOR...`. Base64 turns binary bytes into text so they fit in JSON (it makes them about 33% bigger).

**4. Prompting for structured output**
- The **JSON schema** comes from our Pydantic models (`model_json_schema()`), so the prompt and the validation can't drift apart. There's one source of truth.
- The prompt says "copy, don't calculate". The model only **reads**, and the Auditor does the math.
- `temperature=0` makes the output as deterministic as possible. We want the same reading every time, not creativity.
- "If it isn't shown, omit it. Never guess." Missing data is safer than invented data.

**5. Defensive parsing of LLM output**
Models often wrap JSON in extra text, markdown fences, or `<think>…</think>` reasoning (Nemotron is a reasoning model). `parse_model_json` strips the reasoning and takes the outermost `{…}`. Then **Pydantic validates everything**: a negative amount or a wrong type raises `EvidenceError` rather than flowing into the pay calculation.

**6. Testing LLM code without calling the LLM: fakes and dependency injection**
`extract()` accepts a `client` parameter. In production it's the real OpenAI client; in tests it's `FakeClient`, which returns a canned reply and **records the request**. This is **dependency injection**. It gives us:
- tests that run in milliseconds, cost nothing and are deterministic
- assertions on *what we sent* (temperature 0, a base64 image)
- tests for failure paths (bad JSON, negative money, a blurry image) that are hard to trigger with a real model

We test *our* code's behaviour. The model's accuracy is a separate thing, which we measure against the ground-truth screens.

**7. "Unknown" is a valid answer**
The agent can reply `screen_type: "unknown"` with a reason ("too blurry"). An AI system that can say "I can't read this" is much safer than one forced to produce an answer. For a pay auditor, a confident wrong reading is the worst possible outcome.

### Bugs / surprises and how they were fixed
- **The ₹ sign rendered as ☐.** Arial Unicode predates the rupee sign (added to Unicode in 2010). I wrote a small script that renders ₹ in every system font and compares it to a "missing glyph" render, then switched to Helvetica Neue, which also has a real bold face. The ✓ tick was missing too, so it was replaced with words.
- **Lesson:** *always look at the generated test data.* Unrealistic mocks would have made the model look worse (or better) than it really is.
- **The exact vision model ID isn't published** in the blog or docs we found, so `hello_nebius.py` lists the live models instead of us guessing.

### Interview questions
<details><summary>Q: How do you get reliable structured data out of an LLM?</summary>
I give it the exact JSON schema, generated from my Pydantic models so there's one source of truth. I set temperature to 0 and tell it to copy rather than compute, and to omit rather than guess. Then I parse defensively (stripping reasoning and fences) and validate strictly with Pydantic. Anything invalid raises an error instead of reaching the business logic. I also give it an explicit "unknown" escape hatch.
</details>

<details><summary>Q: How do you unit-test code that calls an LLM?</summary>
With dependency injection: the function takes the client as a parameter, and tests pass a fake that returns canned replies and records the request. That tests my prompt construction, parsing, validation and error paths quickly and deterministically. Model *accuracy* is measured separately against a labelled dataset.
</details>

<details><summary>Q: How will you measure the Evidence agent's accuracy?</summary>
Every mock screenshot has a ground-truth JSON. I run the agent on each one and compare field by field (exact match for money and counts), then report per-field accuracy. There's also a control screen with no issue and an unreadable one, to check it says "unknown" instead of hallucinating.
</details>

<details><summary>Q: How are images sent to a vision model over an API?</summary>
As a base64-encoded data URL (`data:image/png;base64,...`) inside the message content, next to the text part. Base64 makes binary safe to put in JSON, at about 33% size overhead. For large images you'd compress or resize first, which matters for riders on prepaid mobile data.
</details>

<details><summary>Q: Why did you change your schema on Day 2? Isn't that bad planning?</summary>
It's normal: the first version met real-shaped data. Weekly payout screens show totals, not individual orders. Because the schema is covered by tests, the change was safe: I added tests for the new case first, then refactored, and all the old tests still passed.
</details>

### Live run on the real model (later on Day 2)

**Provider switch.** Nebius sign-up requires a bank card, so development now uses **NVIDIA's free API** (build.nvidia.com, no card). It's OpenAI-compatible, so only `.env` changed:
`NEBIUS_BASE_URL=https://integrate.api.nvidia.com/v1` plus an `nvapi-…` key. Text model: `nvidia/nemotron-3-super-120b-a12b`. Vision: `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` ("omni" = multimodal). ⚠️ **The hackathon requires the final submission to run on Nebius**, so we switch back by Day 20. This is why putting the provider in config (Day 1) paid off.

**Results against the ground truth (first real measurement):**
| Screen | Result |
|---|---|
| Blinkit rate cut, Zomato long-distance order | ✅ Perfect |
| Swiggy missing bonus | Numbers right, but the deduction reason was dropped. **The first run read the ₹0 bonus as ₹600 paid**, which hid the planted issue. |
| Zepto clean, Instamart mismatch | `order_earnings` missed tips or long-distance pay, which **hid Instamart's real ₹80 gap** |
| Zomato deduction | Crashed on `"orders": null` → **fixed** (nulls are now treated as "not shown") |
| Swiggy order | `#` kept in the order ID |
| **Blurry** | 🚨 **Hallucinated an entire statement** (2024 dates, 47 orders, ₹14,110) instead of saying "unknown" |

### More bugs and surprises
- **HTTP 503 "ResourceExhausted"** from the free server crashed the first batch run. Fix: set the OpenAI SDK's `max_retries=6` (it retries 429 and 5xx errors with **exponential backoff**), and the runner now catches API errors per image, so one failure doesn't kill the batch.
- **The model ignored our "unknown" escape hatch.** Telling a model "say unknown if you can't read it" isn't enough. You need independent checks in code. (That's Day 3.)
- **Temperature 0 isn't fully deterministic.** The same image gave different bonus amounts on two runs. Large models on shared GPUs can still vary because of batching and floating-point effects.

### More concepts

**8. Retries with exponential backoff**
When a server says "busy" (429 or 503), wait and try again, doubling the wait each time (e.g. 0.5 s → 1 s → 2 s …), usually with random **jitter** so thousands of clients don't all retry at the same moment. Only retry errors that are *temporary* (5xx, 429, timeouts), never 400 "bad request", which will fail again. And make sure a retry is safe: re-reading a screenshot is harmless, but re-*sending* an appeal isn't (that needs idempotency).

**9. Hallucination and why prompts alone can't prevent it**
A model forced to answer will often produce something *plausible* rather than admit uncertainty. Defences, from weakest to strongest:
- prompt instructions ("say unknown")
- **sanity checks in code** (dates must be recent, line items must roughly add up to the net, amounts within normal ranges)
- **self-consistency** (read twice and compare)
- an **image-quality pre-check** (e.g. blur detection) before calling the model
- **a human confirming** the extracted numbers

PayCheck will use several of these together (**defence in depth**).

**10. Measure, don't guess**
Two of seven perfect sounds bad, but it tells us *exactly* what to fix, and every fix can be re-measured. Without ground-truth data we'd only have "it seems to work".

### More interview questions
<details><summary>Q: What happened when you first ran your vision model on real data?</summary>
2 of 7 screens were perfect. The others showed specific issues: missed line items that hid a real ₹80 underpayment, dropped deduction reasons, and, worst of all, a blurry image where the model invented a full statement instead of saying it couldn't read it. Because I had ground-truth data I could measure this exactly, and each problem became a concrete task for the next day.
</details>

<details><summary>Q: How do you handle LLM hallucinations in a system where accuracy really matters?</summary>
In layers. Prompts give the model an explicit "unknown" option, but it doesn't always use it. Code checks for plausibility (dates, totals adding up, ranges). The image can be read twice and compared. And the user confirms the extracted numbers before anything acts on them. The deterministic Auditor never trusts unconfirmed data.
</details>

<details><summary>Q: How do you handle a flaky third-party API?</summary>
Retry only temporary errors (429, 5xx, timeouts) with exponential backoff and jitter. Cap the attempts. Isolate failures so one bad call doesn't crash a batch. Only retry operations that are safe to repeat, and make side-effecting ones idempotent.
</details>

<details><summary>Q: Your hackathon requires Nebius but you developed on NVIDIA's API. Isn't that a problem?</summary>
No. Both are OpenAI-compatible, and the provider URL, key and model names live in configuration, not code. Switching is a `.env` change plus a re-run of the tests and accuracy script. I did it to avoid being blocked on account setup, and it's scheduled before deployment.
</details>

### Open items carried forward
- [ ] Day 3: fix the accuracy issues listed in `ROADMAP.md` (hallucination guard first).
- [ ] Before Day 20: create a Nebius account (card needed), redeem `NEBIUS-DEVPOST-GLOBAL26` plus the Builders Program credits, and switch `.env` back.
- [ ] Regenerate the NVIDIA key at some point (it was pasted into a chat).
- [ ] Optional: add real payout screenshots, with personal details blurred.

---

## Decisions: free, provider-neutral setup + portfolio focus (Sep 24, 2026)

### What changed
- **Purpose clarified:** PayCheck is a **portfolio project** (for interviews), using mock data only. Hackathon submission is optional, because Nebius requires a card.
- **Provider-neutral config:** `NEBIUS_API_KEY` / `NEMOTRON_*` became `LLM_BASE_URL`, `LLM_API_KEY`, `TEXT_MODEL`, `VISION_MODEL`. The default provider is **Ollama on this Mac** (free, private, no key).
- **`--provider` flag** (`ollama | nvidia | gemini | groq | nebius`) in `scripts/check_llm.py` (renamed from `hello_nebius.py`) and in the new `scripts/score_evidence.py`. The providers are defined in `PROVIDERS` in `config.py`.
- **`scripts/score_evidence.py`:** scores a vision model against the ground-truth screens (field accuracy %, whether it refused the blurry image, seconds per image) and saves results to `data/scores/`.
- Downloading the local vision models: `qwen2.5vl:7b` and `llama3.2-vision:11b`.

### Concepts explained

**1. Everything is OpenAI-compatible**
Ollama, NVIDIA, Gemini, Groq and Nebius all implement the same chat-completions API, so one client works with all of them. Only the **base URL, key and model name** change. That's why comparing models became a flag instead of a rewrite.

**2. Local vs cloud models: the trade-off**
| | Local (Ollama) | Cloud free tier (Gemini, Groq) |
|---|---|---|
| Cost | Free forever | Free, with limits |
| Privacy | Data never leaves the machine | Free tiers may use your data (Gemini) |
| Quality | Smaller models (7–11B) | Bigger, usually more accurate |
| Speed | Depends on the laptop | Groq is very fast |
| Reliability | No outages or rate limits | 429 and 503 errors, and terms can change |

**3. Choosing a model with evidence**
Instead of picking by reputation, run every candidate on the **same labelled test set** and compare accuracy, refusal behaviour and latency. The comparison table is itself a portfolio artefact.

### Interview questions
<details><summary>Q: Which model did you use and why?</summary>
I didn't pick by reputation. I built a scoring script over labelled mock screenshots and compared local models (Qwen2.5-VL, Llama 3.2 Vision), NVIDIA's Nemotron, and free cloud tiers on field accuracy, refusing unreadable images, and latency. Gemini 3.5 Flash won on accuracy (98.8%), ahead of Qwen 3.8 on Groq (94.1%), Nemotron Nano Omni (91.8%) and local Qwen2.5-VL 7B (81%). The more useful finding was that **none of them** refused a blurry screenshot, and they all made the same mistakes. That told me the fixes belonged in code (a quality guard, line-item extraction, doing sums in Python), not in picking a different model.
</details>

<details><summary>Q: How would you handle sensitive user data like payslips?</summary>
In a real deployment I'd keep the images on infrastructure I control, such as a self-hosted open model, rather than a free cloud tier whose terms allow training on inputs. PayCheck is built so that's a config switch (the provider URL), not a code change. For the portfolio demo I use only synthetic screenshots.
</details>

<details><summary>Q: How did you keep costs at zero?</summary>
The math is plain code, which costs nothing. LLMs are only used to read screenshots and write explanations. The provider is swappable, so I develop on local Ollama or free tiers. Retries with backoff handle rate limits on the free tiers.
</details>

### Open items carried forward
- [x] Finish the model comparison (see the next entry).
- [x] Put the comparison table in the README.
- [ ] Then continue with Day 3 (hallucination guard first).

---

## Model comparison run (Sep 24, 2026)

### What changed (files)
- `scripts/score_evidence.py`: new `--delay` flag that waits between images to stay under free-tier rate limits.
- `data/scores/`: one JSON result per model.
- `README.md`: a "Choosing the vision model" table.
- `.env`: Gemini and Groq keys added (git ignores this file).

### Commands used
```bash
uv run python scripts/score_evidence.py --provider gemini --model gemini-3.5-flash --delay 15
uv run python scripts/score_evidence.py --provider groq   --model qwen/qwen3.8-27b --delay 3
uv run python scripts/score_evidence.py --provider nvidia --model nvidia/nemotron-3-nano-omni-30b-a3b-reasoning
uv run python scripts/score_evidence.py --provider ollama --model qwen2.5vl:7b
```

### Results
| Model | Field accuracy | Refused blurry | s / image |
|---|---|---|---|
| Gemini 3.5 Flash (free tier) | 98.8% | No | 21.6 |
| Qwen 3.8 27B (Groq) | 94.1% | No | 29.4 |
| Nemotron 3 Nano Omni (NVIDIA) | 91.8% | No | 45.8 |
| Qwen2.5-VL 7B (local) | 81.0% | No | 18.2 |

### Concepts and decisions explained

**1. Shared failures point to the design, not the model**
When four different models from four vendors make the same mistake, swapping models won't fix it. All four invented a statement for the blurry screen, most left the tip line out of `order_earnings`, and all copied the "Adjustment" label into `reason`. Those are prompt and schema problems, so they get fixed in code.

**2. Label vs reason**
A deduction row saying "Adjustment – ₹150" has a *label*, not an *explanation*. With only a `reason` field, the model fills it with the label and the unexplained deduction looks explained. Fix: separate `label` and `reason` fields, or have the Auditor treat vague labels as unexplained.

**3. Free-tier quotas are per model, per day**
Gemini's free tier allows 20 requests per model per day. The SDK's automatic retries (6 per request) used up `gemini-3.8-flash`'s quota within a single run. Retries protect you from short spikes but make a daily cap worse. Pacing requests (`--delay`) keeps one run to 8 requests.

### Bugs / surprises and how they were fixed
- **Gemini 429 "quota exceeded"** → it was the daily cap, not a per-minute limit. Switched to `gemini-3.5-flash` (separate quota) with a 15s delay. The invalid 3.8 result was deleted.
- **`gemini-2.5-flash` returns 404** → retired for new API keys.
- **Groq no longer lists Llama 4 vision models** → sent a one-image test to `qwen/qwen3.8-27b` first; it reads images.
- **Llama 3.2 Vision won't load** → Ollama 0.34.3 says `unknown model architecture: 'mllama'`. Dropped from the comparison. The 8 GB model is still on disk.
- **Local Qwen adds `Z` (UTC) to IST times** → it shifts times by 5.5 h, and one screen failed validation. Another reason not to use it as the default.

### Interview questions
<details><summary>Q: Your best model scored 98.8%. Why not just ship it?</summary>
Because accuracy on readable screens isn't the risk. It confidently made up a full payout statement from a blurry image, and so did every other model. For a tool whose output becomes a formal complaint, one made-up number is worse than "I can't read this". So the guard lives in code: image-quality checks, sanity checks (dates near today, line items that add up to the net pay), and asking the worker to confirm.
</details>

<details><summary>Q: How do you work with free-tier rate limits?</summary>
First, read the actual error: Gemini's 429 named a per-day quota of 20 requests per model, and automatic retries made that worse by spending it. Then pace requests, keep retries for short spikes only, and keep the provider swappable so a quota or deprecation (like `gemini-2.5-flash` being retired) is a config change.
</details>

### Open items carried forward
- [ ] Day 3: hallucination guard first, then the items added to `ROADMAP.md` (label vs reason, timezone).
- [x] Decide the default `VISION_MODEL` for development → **NVIDIA Nemotron** (`.env` switched). Gemini 3.5 Flash is the most accurate but allows only 20 requests per day, so it's used for final scoring runs instead.
- [ ] Optional: delete `llama3.2-vision:11b` (`ollama rm llama3.2-vision:11b`) to free 8 GB.

---

## Day 3 — Evidence agent accuracy pass (Sep 25, 2026)

### What changed (files)
- `src/paycheck/image_quality.py` (new): `quality_problem(image)` rejects files that aren't images, images under 300 px wide, and blurry images, **before** any model is called.
- `src/paycheck/schemas.py`:
  - `EarningsLine` and `PayoutStatement.earnings_lines`. `order_earnings` is now summed from the lines in Python.
  - `Deduction.label` (the row text as shown). Code decides `reason`: a specific label ("Platform fee") counts as the reason, a vague one ("Adjustment", "Other") means unexplained.
  - `Order.order_id` drops a leading `#`. `Order.completed_at` is always India time (`Asia/Kolkata`), whatever zone the model attached.
- `src/paycheck/evidence.py`:
  - `extract(..., reads=1, today=None)` runs the quality check first, then the model, then sanity checks.
  - `EvidenceResult.warnings`: totals that don't add up, dates in the future or more than a year old, a pay period over 31 days, and (with `reads=2`) fields that changed between two reads.
  - `confirmation_text(result)`: the plain-language message the worker confirms ("Is this correct? Reply YES…"). Unreadable screens get "please send a clearer photo". `rupees()` formats Indian style (₹1,23,456).
  - Prompt now asks for every earnings row plus a deduction `label`, and no totals.
- `scripts/score_evidence.py`: compares times by clock time. `scripts/extract.py`: prints the worker message too.
- `pyproject.toml`: Pillow moved from dev to runtime dependencies (the app now uses it).
- Tests: 19 → 43.

### Commands used
```bash
uv run pytest -q
uv remove --dev pillow && uv add pillow
uv run python scripts/score_evidence.py --provider nvidia --model nvidia/nemotron-3-nano-omni-30b-a3b-reasoning
```

### Results (same model, same 8 screens)
| | Day 2 | Day 3 |
|---|---|---|
| Field accuracy | 91.8% | **97.6%** (83/85) |
| Blurry screen refused | No (made up a statement) | **Yes**, in 0.0 s with no model call |
| Seconds / image | 45.8 | 31.1 |

Remaining misses: the Swiggy bonus `paid_amount` read as ₹600 instead of ₹0 (the same misread as Day 2), and a Zepto "Bag & T-shirt EMI" classed as `penalty` instead of `other`. The bonus misread is **caught**: the totals no longer add up (₹4,120 + ₹600 − ₹10 ≠ ₹4,110), and a live two-read run flagged `incentives[0].paid_amount` as changed.

### Concepts and decisions explained

**1. Measure the image, don't ask the model**
Asking a model "can you read this?" failed on Day 2: all four models said yes to a blurry image. A **Laplacian** is a small edge-detecting filter. Sharp text has strong edges, so the variance of the filtered image is high, and blur smooths edges away, so it drops. Two details mattered: resize to a fixed width first (otherwise phone resolution changes the score), and use an offset of 128 so negative edge values aren't clipped to zero. That widened the gap from about 3× to about 10× (blurry 42 vs sharp 439–568). The threshold of 100 leaves room on both sides.

**2. Let the model read, let code decide**
Every fix today follows the same pattern: move a judgement out of the model into code.
- *Sums:* the model lists rows; Python adds them up. It can't "forget" the ₹180 long-distance line any more.
- *"Is this deduction explained?":* the model copies the label; a list of vague labels decides. My first prompt ("a vague label isn't a reason") made Nemotron drop *every* reason, including "Platform fee". The live run showed this, and the fix was to stop asking the model at all.
- *Timezones:* the screen shows India time, so code sets India time and ignores whatever zone the model wrote.

**3. Warnings, not rejections**
"Totals don't add up" can mean a misread, or that the platform really underpaid (the Instamart ₹80 gap). Rejecting it would throw away the very evidence PayCheck exists to find. So sanity checks produce **warnings** that the worker checks in the confirmation step, and the Auditor (Day 4) decides what they mean.

**4. Two reads, and comparing the right things**
Even at temperature 0, a model can give different answers for the same image. `reads=2` compares the two replies field by field. My first version also compared *computed* fields, so one misread showed up three times (`paid_amount`, `shortfall`, `computed_net`). Pydantic's `model_dump(exclude_computed_fields=True)` limits the comparison to what the model actually read. It's off by default because it doubles cost and time.

**5. Confirm with the worker before auditing**
The confirmation message is plain language, uses Indian number format, marks unexplained deductions "(no reason given)" and lists warnings. It's the human check between the model and anything that becomes a complaint. The actual reply handling comes with the bot (Day 11).

### Bugs / surprises and how they were fixed
- **First live run: 87.2%, lower than Day 2.** Two causes: (1) Nemotron dropped the reason for self-explanatory deductions. The Day 2 scores show it did that before too, so the fix was to decide in code from `label`. (2) Zepto once replied with reasoning text and no JSON, which I couldn't reproduce on the rerun (see open items).
- **A bonus row counted twice**: in one live read, "Weekend bonus ₹0" ended up in both `earnings_lines` and `incentives`. Harmless at ₹0. At ₹600 it would be counted twice, but the net-mismatch warning would catch it.
- **Existing tests used fake PNG bytes**, which the new quality check (correctly) rejects. The tests now use a real mock screenshot; the model is still faked.

### Interview questions
<details><summary>Q: How did you stop the model from hallucinating on bad images?</summary>
I stopped relying on the model for that. Four models from four vendors all "read" a blurry screenshot and made up a statement. So there's a cheap check before the model: variance of the Laplacian, a standard sharpness measure, at a fixed width. The blurry test image scores 42 and real ones score 439–568, so the threshold of 100 has margin on both sides. Blurry images get "please send a clearer photo" and never reach the model, which also saves an API call. After the model, sanity checks catch misreads the image check can't: dates far from today, and totals that don't add up.
</details>

<details><summary>Q: Accuracy went from 91.8% to 97.6% without changing the model. How?</summary>
By moving decisions from the model into code. The model lists every earnings row and Python adds them up, instead of the model giving a total and skipping lines. It copies each deduction's label, and code decides whether that label explains anything. Code also sets the timezone and cleans up order IDs. Interestingly, my first prompt fix made accuracy *worse* (87.2%), because telling the model "vague labels aren't reasons" made it drop every reason. The scoring script caught that straight away, which is why I built it before changing anything.
</details>

<details><summary>Q: Why not reject statements where the numbers don't add up?</summary>
Because that's often exactly the underpayment we're looking for. In one mock, the line items add up to ₹2,610 but only ₹2,530 was paid. The system can't tell a misread from a real shortfall on its own, so it flags the mismatch, asks the worker to confirm the numbers against their screen, and then the deterministic Auditor treats a confirmed mismatch as a finding.
</details>

<details><summary>Q: The model is non-deterministic even at temperature 0. How do you handle that?</summary>
An optional second read compares both replies field by field and lists any field that changed, only for the values the model read (not totals computed from them). In a live run it caught the one field that matters most on that screen: whether a ₹600 bonus was paid. It doubles cost and time, so it's a switch. A sensible default would be to use it on high-stakes screens, such as before drafting an appeal.
</details>

### Open items carried forward
- [ ] Zepto once replied with reasoning and no JSON (not reproduced). Consider one automatic retry when a reply has no JSON.
- [ ] Bonus rows sometimes land in both `earnings_lines` and `incentives`. Consider dropping earnings lines whose label matches an incentive name.
- [ ] Deduction `type` is sometimes wrong (EMI → `penalty`). It matters to the Auditor on Day 4 only if rules depend on type.
- [ ] Optional: rescore Gemini 3.5 Flash with the Day 3 fixes (uses 8 of its 20 requests per day).
- [ ] Carried: regenerate the NVIDIA key, create a Nebius account before Day 20, optionally `ollama rm llama3.2-vision:11b`.

---

## Day 4 — The Auditor (Sep 26, 2026)

### What changed (files)
- `src/paycheck/auditor.py` (new): deterministic Auditor, with no LLM involved.
  - `RateCard`: a platform's pay rules **from a date on** (`min_per_order`, `per_km` + `paid_km` = drop or pickup+drop, `long_distance_km`/`long_distance_pay`, `free_wait_minutes`/`wait_pay_per_minute`). A field left out means "rule unknown", and that check is skipped.
  - `Finding`: `kind`, `category` (`rule_violation` / `rule_change`), `amount`, `detail` (facts with numbers), `rule` (which rule, from which card), and a computed `route` (`advocate` / `collective`).
  - `AuditReport`: findings, notes, `total_owed` (violations only), `lost_to_rule_changes`.
  - `audit(evidence_result)`, `audit_statement(...)`, `audit_order(...)`.
  - 7 finding kinds: `net_shortfall`, `incentive_unpaid`, `unexplained_deduction`, `below_minimum_pay`, `wait_unpaid`, `distance_underpaid` (rule violations) and `rate_cut` (rule change).
- `data/rate_cards.json` (new): **illustrative** rate cards for the 5 mock platforms. Blinkit has two dated cards (₹25 from 1 Jun, ₹15 from 1 Sep) so a rate cut is visible.
- `src/paycheck/schemas.py`: an earnings line with the same name as an incentive is dropped, so a bonus can't be counted twice.
- `scripts/audit_mocks.py` (new): runs the Auditor on every mock's ground truth and prints findings next to the planted issue.
- `tests/test_auditor.py` (new, 28 tests) + 1 schema test. Tests: 43 → 72.
- README: new "The Auditor" section. ROADMAP: Day 4 ticked.

### Commands used
```bash
uv run pytest -q tests/test_auditor.py   # first run: ModuleNotFoundError (tests written first)
uv run pytest -q
uv run python scripts/audit_mocks.py
```

### Results
| Mock screen | Planted issue | Auditor finding |
|---|---|---|
| Swiggy weekly | ₹600 bonus not paid (41/40) | `incentive_unpaid` ₹600 → advocate |
| Zomato weekly | ₹150 "Adjustment", no reason | `unexplained_deduction` ₹150 → advocate |
| Blinkit weekly | rate cut ₹25 → ₹15, paid correctly | `rate_cut` ₹960 (96 × ₹10) → **collective** |
| Zepto weekly | none (control) | no findings |
| Instamart weekly | ₹80 missing from net | `net_shortfall` ₹80 → advocate |
| Swiggy order | 27 min wait, ₹0 wait pay | `wait_unpaid` ₹17 (17 min × ₹1) → advocate |
| Zomato order | 9.2 km drop, no return pay | `distance_underpaid` ₹20 → advocate |

7/7 correct, with no extra findings. This is on ground truth; image → report end to end comes on Day 5.

### Concepts and decisions explained

**1. Two kinds of "unfair": broken rule vs worse rule**
A worker paid ₹0 of a ₹600 bonus they earned can appeal: the platform broke its own rule. A worker paid exactly ₹15/order after the minimum dropped from ₹25 can't: nothing was broken. The second still matters, but only in aggregate ("₹/order down 40% in this zone since 1 Sep"). So every finding carries a `category`, and `route` follows from it: violations → Advocate (Day 8), changes → Collective Insights (Day 17). `total_owed` counts only violations, so an appeal never asks for money the rules don't owe.

**2. Rate cards are dated data, not code**
Rules live in `data/rate_cards.json` with an `effective_from` date. The Auditor picks the card in effect on the statement's start date (or the order's date) and compares it with the card it replaced. That one design gives three things: old statements are judged by old rules (an August Blinkit week is `below_minimum_pay` ₹648 under the ₹25 card), rate cuts are detected by diffing two cards, and the Rights Researcher (Day 7) can add real cards without code changes. A rate change is reported for 90 days, and after that it's just the rate.

**3. Unknown rule = skip, never guess**
Every rate card field is optional. Blinkit's card says nothing about waiting pay, so a 40-minute Blinkit wait produces no finding. Guessing a rule would produce confident, wrong appeals, and a wrong appeal costs the worker credibility with support. Platforms with no card at all (Rapido today) still get the checks that need no rules (bonus paid, deductions explained, totals add up), plus a note saying the rest wasn't checked.

**4. Tolerance, and which direction counts**
Gaps of ₹1 or less are ignored (per-order rounding). Being paid *more* than the lines add up to is a note, not a finding: it usually means a row wasn't read, and it's never something to appeal.

**5. What weekly screens can and can't prove**
Weekly screens give totals, not orders. So the minimum-pay check on a statement can only test the average: 96 orders must earn at least 96 × minimum. One order paid below minimum inside a good week is invisible there. Order screens are checked one by one.

**6. Checks don't overlap, so money isn't double-claimed**
`net_shortfall` compares line items with the net paid, using the bonus amount *paid*. `incentive_unpaid` compares promised with paid. They measure different gaps, so the ₹600 bonus appears once. The same reasoning led to today's schema fix: a bonus row read as both an earnings line and an incentive would have made the clean Zepto screen show a **false ₹400 shortfall**. That was a Day 3 open item that became a real bug once the Auditor existed.

### Bugs / surprises and how they were fixed
- **Double-counted bonus → false shortfall.** Found by thinking through how Day 3's "bonus lands in both lists" live-read behaviour would flow into `net_shortfall`. Fixed test-first in `PayoutStatement`: earnings lines named like an incentive (case/space-insensitive) are dropped before summing.
- **A test that contradicted itself:** "a card without wait rules skips the wait check" used a Blinkit order dated 19 Sep, which also (correctly) triggered the Sep rate cut. Moved the order to December, outside the 90-day window. The test was wrong, not the code.
- The Zomato deduction reads "deducted as 'other'" on ground truth because the truth JSON has no `label`. In a live read it will say "Adjustment".

### Interview questions
<details><summary>Q: Why is the Auditor plain Python and not the LLM?</summary>
Because a pay claim has to be exactly right and reproducible. LLMs make arithmetic slips and give different answers on reruns (Day 3 showed that even at temperature 0). The Auditor is deterministic: same statement + same rate card = same findings, every time, and each finding says which rule from which dated card it used. The LLM's job (Day 5) is only to explain those findings in the worker's language, and it gets the numbers, it doesn't produce them.
</details>

<details><summary>Q: How do you distinguish underpayment from a policy the worker just doesn't like?</summary>
Every finding is either a `rule_violation` (paid less than the platform's own rule in effect at that date) or a `rule_change` (paid correctly, but the rule got worse versus the previous card). Only violations go to appeals. Changes go to the collective layer, because they're a fact about the platform, not a mistake in one payout. The Blinkit mock shows this: paid correctly at ₹15, but that's ₹960 less over 96 orders than a month earlier.
</details>

<details><summary>Q: What happens when you don't know a platform's rules?</summary>
Every rule field is optional, and a missing rule means the check is skipped with a note, not guessed. The checks that need no outside rules still run: a met bonus target must be paid, every deduction must be explained, and the line items must add up to the net paid. Those catch 3 of the 6 planted issues with no rate card at all.
</details>

<details><summary>Q: How did you test it?</summary>
Tests first (the first run failed on the missing module), then code. One parametrized test runs all 7 labelled mock screens and asserts the exact list of (kind, amount), so any extra finding fails the test as well as a missing one. The rest cover the edges: tolerance, overpayment, target not met, card chosen by date, rate change window, missing trip data, unknown rules, no rate card.
</details>

### Open items carried forward
- [ ] Rate cards are illustrative. Day 7: Rights Researcher sources real ones (with URLs in `source`).
- [ ] Unexplained deduction cites a generic rule. Day 7: attach the actual legal basis (Karnataka gig-workers law) once researched and verified.
- [ ] Rate cut `amount` is only known for a cut minimum. Per-km and waiting-pay cuts are reported with no amount (would need per-order km/wait data; GPS on Day 13).
- [ ] Deduction `type` misreads (EMI → penalty) still don't matter: no rule uses `type` yet.
- [ ] Carried from Day 3: retry when a reply has no JSON; regenerate the NVIDIA key; Nebius account before Day 20.
- [ ] Day 1–4 work is still uncommitted.

---

## Day 5 — The Explainer + end-to-end CLI (Sep 27, 2026)

### What changed (files)
- `src/paycheck/explainer.py` (new): `explain(report, language=...)` → `Explanation(text, source="model"|"template", problem)`.
  - The system prompt gives the model the audit JSON and strict rules: use only amounts in the check, say the amount owed first, violations = "you can appeal", rule changes = "counted with other workers", no jargon, under 120 words.
  - **Number guard** in code: `amounts_in()` finds every ₹ / Rs / INR amount in the reply; `unsupported_amounts()` rejects any amount not in the audit (findings, totals, details, rules, notes). The reply must also contain `total_owed` when it's above 0.
  - Any failure (invented amount, missing amount owed, empty reply, API error, no `TEXT_MODEL`) → `template_text()`: the same findings in fixed wording. `<think>` blocks are stripped first.
- `scripts/check_pay.py` (new): the end-to-end CLI. Screenshot → "what I read" → worker confirms (or `--yes`) → audit → report. `--truth <mock>` uses ground truth (no vision call), `--all` runs every mock, `--language Hindi` etc.
- `tests/test_explainer.py` (new, 13 tests incl. parametrized ones). Tests: 72 → 96.
- README: new "The Explainer" section. ROADMAP: Day 5 ticked.

### Commands used
```bash
uv run pytest -q tests/test_explainer.py   # tests first
uv run pytest -q                           # 96 passed
uv run python scripts/check_pay.py --truth swiggy_weekly_missing_bonus --yes
uv run python scripts/check_pay.py --truth swiggy_weekly_missing_bonus --yes --language Hindi
uv run python scripts/check_pay.py data/mock_screens/swiggy_weekly_missing_bonus.png --yes   # live vision read
```

### Results (ground truth → audit → Nemotron report)
| Mock | Audit | Report (model, passed the guard) |
|---|---|---|
| Swiggy weekly | `incentive_unpaid` ₹600 | "You are owed ₹600.00 … promised a weekend bonus but didn't pay it … you can appeal" |
| Zomato weekly | `unexplained_deduction` ₹150 | "took ₹150 off your payout without saying why" |
| Blinkit weekly | `rate_cut` ₹960 (collective) | "paid according to the new rates … not an individual mistake … adding it to other workers' reports" |
| Zepto weekly | none | "correct and nothing is owed" |
| Instamart weekly | `net_shortfall` ₹80 | "You are owed ₹80" |
| Swiggy order | `wait_unpaid` ₹17 | "owes you ₹17.00 for the extra waiting time" |
| Zomato order | `distance_underpaid` ₹20 | "paid less than its own distance rules" |

7/7 correct tone and category, all from the model (no template fallbacks). Hindi output for the Swiggy mock kept ₹600 and passed the guard.

### Concepts and decisions explained

**1. The LLM explains, code decides**
Day 4 made the Auditor deterministic. Day 5 keeps that line: the model only rewrites findings into friendly words. It never sees the screenshot and never computes. That's what makes the output checkable.

**2. Verify the output, don't just trust the prompt**
The prompt says "never invent a number", but a prompt is a request, not a guarantee. So code extracts every amount in the reply and checks it against the set of amounts the audit actually contains. This is a cheap, exact hallucination check that works in any language, because the digits stay Latin (₹600) even in Hindi text.

**3. A template fallback instead of an error**
If the model fails the check, the worker still gets an answer: the same findings in fixed wording. It's stiffer but always correct. `source` and `problem` record which path was used, so we can later measure how often the model fails the guard.

**4. The confirm step sits before the audit**
The CLI shows "what I read" and waits for YES before auditing. A wrong read would produce a confident, wrong appeal, and that is worse than asking one question.

### Bugs / surprises and how they were fixed
- **Double period** in audit sentences ("… rule.." ) when the rule text already ended with a full stop → `rule.rstrip('.')` in the template.
- **EOF crash** in the interactive confirm prompt when input is piped / closed → treated as "no" ("Stopped: fix the numbers and send again").
- **Live read surprise:** on the real Swiggy PNG, Nemotron read the bonus as *paid ₹600* (truth: ₹0). The two reads disagreed and the sum check flagged a ₹600 gap, so the audit still found ₹600 owed, but as `net_shortfall` instead of `incentive_unpaid`. The money is right, the reason is wrong. This is exactly what the confirm step is for, and it shows the Day 3 multi-read warnings earning their keep.
- The model copies decimals from the JSON ("₹600.00"). Harmless (the guard compares values, not strings) but reads a bit stiff.

### Interview questions
<details><summary>Q: How do you stop the LLM from hallucinating money amounts?</summary>
Two layers. The prompt forbids new numbers, and code enforces it: every ₹ amount in the reply is parsed and must exist in the audit, and the amount owed must be present. If not, we discard the model text and use a template built from the same findings. The model can make the wording better, never the numbers worse.
</details>

<details><summary>Q: Why not just use the template always?</summary>
The template is correct but robotic and English-only. The model gives short, friendly text in the worker's own language (Hindi, Kannada, Tamil), which matters for workers who don't read English well. The guard lets us get that benefit without the risk.
</details>

<details><summary>Q: How did you test an LLM component deterministically?</summary>
With a fake client that returns fixed replies: a good one, one with an invented amount, one missing the amount owed, an empty one, one with a `<think>` block, and one that raises. Each asserts which path (`model` or `template`) was taken. Live model runs on the 7 mocks were a manual check on top.
</details>

### Open items carried forward
- [ ] Live vision reads still misread the Swiggy bonus sometimes → the reason can be wrong even when the amount is right. Consider preferring the incentive row when the gap equals an incentive amount.
- [ ] Format amounts as the Auditor does (₹600, not ₹600.00) in the prompt input.
- [ ] Only English and Hindi checked. Try Kannada / Tamil before the demo.
- [ ] Carried: real rate cards + legal basis (Day 7), retry on no-JSON reply, regenerate the NVIDIA key, Nebius account before Day 20.
- [ ] Day 1–5 work is still uncommitted.

---

## Day 6 — The Orchestrator + per-worker memory (Sep 28, 2026)

### What changed (files)
- `src/paycheck/orchestrator.py` (new): `Orchestrator.handle(Message) -> Reply`. One message in, one reply out, with `Reply.agent` saying who answered (`evidence`, `auditor`, `memory`, `orchestrator`).
  - Image → Evidence agent → the read is stored as *pending* → "Is this correct?"
  - `yes` / `haan` / `हाँ` → Auditor → saved → Explainer in the worker's language. `no` / `nahi` → pending read thrown away.
  - `history`, a language name (`hindi`, `ಕನ್ನಡ`...), anything else → help.
  - `detect_intent()` is plain keyword matching (English, Hinglish, Devanagari).
  - Agents are **injected** (`read_screen=`, `explain=`), so tests use fakes and never hit the network.
- `src/paycheck/memory.py` (new): SQLite store with 3 tables:
  - `workers`: language + the pending read (EvidenceResult as JSON).
  - `audits`: every confirmed audit, `UNIQUE(worker_id, platform, subject)` so the same payout sent twice is stored once.
  - `queue`: each finding, tagged `advocate` or `collective` by its route. Day 8 (Advocate) and Day 17 (Collective) will read from here.
- `scripts/chat.py` (new): terminal chat that behaves like the future WhatsApp bot. `/truth <mock>` (no vision call) or `/image <path>` (live read).
- `tests/test_orchestrator.py` (new, 35 tests). Tests: 96 → 131.
- `.gitignore`: `data/paycheck.db`. README: "The Orchestrator" section. ROADMAP: Day 6 ticked.

### Commands used
```bash
uv run pytest -q tests/test_orchestrator.py   # tests first: failed on missing modules
uv run pytest -q                              # 131 passed
printf '/truth swiggy_weekly_missing_bonus\nyes\nhistory\n' | uv run python scripts/chat.py --fresh
uv run python scripts/chat.py                 # interactive, remembers you in data/paycheck.db
```

### Results (scripted chat, live Nemotron explainer)
- Swiggy bonus → "You are owed ₹600" · Swiggy order → "₹17 for the wait time"
- Same order sent again → explained, plus "You already sent me this one, so I haven't counted it again."
- `language hindi`, then Blinkit rate cut → reply in Hindi, ₹960, "not a mistake you can appeal alone"
- `history` → "3 screenshots, owed ₹617" with per-check lines; Blinkit shows "paid ₹960 less after a rate cut"

### Concepts and decisions explained

**1. Why routing is code, not an LLM**
A worker can do about five things: send a screenshot, say yes, say no, ask for history, change language. Keywords cover that for free, instantly, and the same way every time. The key reason is safety: the YES before an audit is the one step that must not be skipped. If an LLM classified intent, a vague "ok thanks" or a misread Hindi reply could trigger an audit (and later an appeal) of numbers the worker never checked. An LLM intent fallback can come with voice (Day 9), where transcripts are messier, but only for the non-critical intents.

**2. Stateless agents, stateful orchestrator**
Chat arrives one message at a time. The screenshot and the "yes" are separate HTTP requests, maybe minutes apart, maybe after a server restart. So the Orchestrator writes the pending read to SQLite and reads it back on "yes". The agents themselves remember nothing, which keeps them easy to test and reuse. There's a test that restarts (a new `Memory` on the same file) between the screenshot and the yes.

**3. Why SQLite**
One file, no server, in the Python standard library, survives restarts, and it's enough for a demo with hundreds of workers. Objects are stored as the same Pydantic models' JSON, so there's no hand-written mapping. Money is stored as **text**, not REAL: floats can't represent ₹0.10 exactly, and a pay auditor that rounds is not trustworthy. Moving to Postgres later is a small change because everything goes through the `Memory` class.

**4. Idempotency: the same payout counted once**
Workers will send the same screenshot twice ("did it go through?"). Without protection, history would say ₹1,200 owed instead of ₹600, and the Advocate would draft two appeals. The database enforces it with `UNIQUE(worker_id, platform, subject)` + `INSERT OR IGNORE`, so a duplicate is rejected at the data layer, not by code that might forget to check.

**5. A queue between agents**
Findings aren't acted on in the chat turn. They're written to a `queue` table with their route. The Advocate (Day 8) and Collective Insights (Day 17) read from it later. This decouples them: the chat reply stays fast, and a later agent can fail and retry without the worker resending anything.

**6. Dependency injection for testing**
`Orchestrator(memory, read_screen=..., explain=...)`. Production uses the real Evidence agent and Explainer. Tests pass a fake reader that returns mock ground truth and an explainer forced onto the template. 35 tests run in about 0.2 s, with no API key.

### Bugs / surprises and how they were fixed
- **A test that tested the wrong thing:** "history shows money lost to rate cuts" asserted `"owed ₹0" not in text`, but the header correctly says "In total you're owed ₹0." The code was right. I rewrote the assertion to check the line that matters ("₹960 less after a rate cut").
- **History was misleading for rate cuts:** the Blinkit line said "nothing owed", which is true but hides the ₹960 the worker lost. It now says both.
- **Hindi Devanagari and punctuation stripping:** the usual `re.sub(r'[^\w\s]', '', text)` turns "हाँ" into just "ह" (checked: Devanagari vowel signs and the chandrabindu aren't `\w`), so "yes" in Hindi would stop matching. Only punctuation at the ends of words is stripped (`strip("!.?,।...")`), and the Devanagari full stop `।` is included.
- "1 screenshots" → pluralized.

### Interview questions
<details><summary>Q: How does a multi-agent system keep state across a chat?</summary>
The agents are stateless functions: screenshot → data, data → findings, findings → text. The Orchestrator is the only stateful part, and it keeps all state in SQLite keyed by worker: the read waiting for confirmation, language, past audits, and a queue of findings for downstream agents. Every message is handled as: load state → route → call one agent → save state → reply. That survives restarts and would work behind several server processes (with Postgres instead of SQLite).
</details>

<details><summary>Q: Why not let an LLM decide which agent to call?</summary>
The decision space is tiny and one branch is safety-critical (never audit or appeal without the worker's explicit YES). Keyword routing is free, instant, deterministic and fully testable. An LLM router adds cost, latency and a failure mode (misreading "ok thanks" as consent) for no gain here. I'd add a model only as a fallback for free-form or voice input, and never for the consent step.
</details>

<details><summary>Q: How do you prevent double-counting when a user sends the same thing twice?</summary>
Idempotency at the database: a unique key on (worker, platform, subject) and `INSERT OR IGNORE`. The duplicate still gets a reply (the explanation plus "already counted"), but no second audit row and no second queued appeal. Putting the rule in the schema means no future code path can forget it.
</details>

<details><summary>Q: How did you test the orchestrator without calling the model?</summary>
Dependency injection. The constructor takes `read_screen` and `explain` functions. Tests pass a fake reader that returns the mock screens' ground truth and an explainer with no model (so it uses the template). That covers routing, memory, queues, duplicates, language, worker isolation and restart persistence in 35 fast, deterministic tests. The live model was checked by hand through `scripts/chat.py`.
</details>

### Open items carried forward
- [ ] Fixed replies (help, history, "already sent") are English only. Only the Explainer follows the worker's language. Translate on Day 9.
- [ ] "Tell me what's different" isn't supported yet: any correction just discards the read. Consider field corrections ("bonus paid 0") later.
- [ ] Worker ids will be WhatsApp phone numbers (PII). Hash them before storing (Day 21 privacy pass).
- [ ] Queue items are never marked done: the Advocate (Day 8) will set `status`.
- [ ] A repeat "yes" on the same payout calls the Explainer model again. It could reuse the stored report text.
- [ ] Carried: real rate cards + legal basis (Day 7), live-read bonus misclassification, ₹600.00 formatting, Kannada/Tamil check, retry on no-JSON reply, NVIDIA key regeneration, Nebius before Day 20.

---

## Day 7 — The Rights Researcher (Sep 28, 2026)

### What changed (files)
- `src/paycheck/researcher.py` (new): `Researcher.research(topic, platform=, state=) -> Brief`. Four topics: `rate_card`, `incentives`, `law`, `grievance`.
  - **Search:** DuckDuckGo (`ddgs`, no key) finds 5 pages. Jina Reader (`r.jina.ai`, no key, handles PDFs) reads the top 3, and `best_passages()` keeps only the paragraphs that share the most words with the query (max 4,000 characters). If `TAVILY_API_KEY` is set, Tavily does both steps instead.
  - **Read:** the Nemotron text model turns the pages into facts `{claim, url, quote}`. For `rate_card`, it also returns rates `{field, value, url, quote}`.
  - **Check (code, not the model):** `grounding_problem()` checks that the URL is one of the search results, that the quote is in that page word for word (ignoring case and whitespace), and that every number in the claim is in the quote. Failures go to `brief.rejected` with the reason.
  - **Rates** come back as `RateCandidate(verified=False)`, only for fields `RateCard` knows. Nothing writes to `rate_cards.json`.
  - **Cache:** a `research` table in `data/paycheck.db`, keyed by (topic, subject), 7 days. Only model-checked briefs are cached; a failed search raises and is not cached.
- `scripts/research.py` (new): one topic, or `--demo` (Karnataka law, Swiggy/Blinkit grievance in Karnataka, Swiggy incentives, all 5 rate cards). `--refresh` skips the cache.
- `tests/test_researcher.py` (new, 48 tests). Tests: 131 → 179.
- `pyproject.toml`: `httpx` is now a main dependency, and `ddgs` was added. README: "The Rights Researcher" section. ROADMAP: Day 7 ticked, Tavily no longer a prerequisite. `.env.example`: Tavily marked optional.

### Commands used
```bash
uv run pytest -q tests/test_researcher.py        # tests first: failed on the missing module
uv add httpx ddgs
uv run python scripts/research.py law --state karnataka   # ~90 s, mostly the model
uv run python scripts/research.py --demo
uv run pytest -q                                  # 179 passed
```

### Results (live, DuckDuckGo + Jina + Nemotron via NVIDIA build)
| Question | Facts kept | Dropped | Quality |
|---|---|---|---|
| Karnataka law | 8 | 0 | **Strong.** From the Karnataka bill PDF (`kla.kar.nic.in`) and the ILO copy of the Act: deductions must be explained on the invoice, pay at least weekly with no delay, IDRC for payout and deduction grievances. |
| Swiggy grievance, Karnataka | 5 | 0 | **Useful.** Deccan Herald on the notified rules: complain **within 7 days** of learning of the violation. Swiggy's own grievance policy PDF: portal and email, 7–30 day resolution. |
| Blinkit grievance, Karnataka | 0 | 0 | **Correct refusal.** All 5 results were about *customer* complaints, and the model returned nothing rather than stretch them. |
| Swiggy incentives | 7 | 1 | Blog source (40 h login, <5% rejection, 4.5★, ₹1,000–1,800 weekly). One fact with a made-up quote was dropped. |
| Rate cards (5 platforms) | 1–7 each | 0–2 | **Weak sources:** mostly `alphareach.tech`, an SEO blog. Platforms don't publish official rate cards. |

### Concepts and decisions explained

**1. No card, no key: DuckDuckGo + Jina Reader instead of Tavily**
Tavily asked for card details, so I swapped the search step. The Researcher takes `search` as a parameter, so this changed one function and no tests of the agent itself. But DuckDuckGo gives only a ~300-character snippet per result, and the facts that matter are deep in the page (the IDRC deadlines are in section 22 of the Act). So a second step reads the page with Jina Reader and keeps the most relevant paragraphs. That's roughly what Tavily's "advanced" search does for you.

**2. Grounding: the model must quote, and code checks the quote**
A rights fact is only useful if the Advocate can cite it in an appeal. The model has to copy a quote word for word, and code checks that it's really in the page and that every number in the plain-English claim is in the quote. This is the same idea as the Explainer's amount check (Day 5): the model may rephrase, but it may not add facts. In the live run it caught real hallucinations, e.g. "Swiggy deducts 1% TDS" with a quote that wasn't on the page.

**3. Numbers written as words**
The Act says "within forty five days", but the model's claim says "45 days". A digits-only check would reject a correct fact. `numbers_in()` also reads English number words ("forty five", "forty-five", "fourteen"). "Forty five" becomes 45 and not also 5, because the tens pass replaces the phrase before units are read.

**4. What grounding can't catch: a misread that uses real numbers**
The Blinkit quote "₹25–₹50 per order, plus ₹6–₹10 per km beyond about 3 km" produced a candidate `long_distance_pay = ₹6`, but ₹6 is a per-km rate, not a long-distance bonus. Every number is in the quote, so the check passes. The same happened with "pays ₹20 to ₹40" becoming "a minimum of ₹20", and Instamart's "ranges from Rs 15" becoming "guarantees a minimum of ₹15". **This is why rates stay `verified=False` and a person approves them.** A quote check proves the number exists on the page, not that it means what the model says.

**5. The bigger finding: there is no official rate card to find**
Every rate came from blogs, and platforms don't publish rate cards. That supports the product's core design: the rules that count are the ones on the worker's own payout screen and in-app notices (e.g. Blinkit's "minimum per order ₹15 (was ₹25)"), plus what riders report. The Researcher is strong on **law and grievance channels**, which are public, and weak on rates. That's fine, because the Auditor never needed web rates to be right.

**6. Cache only what's good**
Only model-checked briefs are cached. If Nemotron was down and the brief holds only raw links, caching it would block a real answer for 7 days. A failed search raises instead of returning an empty brief, so "search is down" is never saved as "there is no law".

### Bugs / surprises and how they were fixed
- **Tavily needed card details.** Switched to DuckDuckGo + Jina Reader (above). Tavily stays optional.
- **Jina returned a law firm's disclaimer as the "page"** when the PDF behind it gave a 500 error. `read_page()` now treats Jina's `Warning: Target URL returned error` as unreadable and keeps the search snippet.
- **Blinkit grievance printed nothing**, because a model-read brief with zero facts showed no links. The script now lists the sources whenever no fact survives.
- **`"2025,"` parsed as a number with a trailing comma:** the number regex only allows commas between digit groups (`\d+(?:,\d+)*`).

### Interview questions
<details><summary>Q: How do you stop a research agent from hallucinating facts?</summary>
Make every fact checkable, then check it in code. The model returns a claim, the source URL and a word-for-word quote. Code verifies that the URL was a search result, the quote is on that page, and every number in the claim is in the quote. Anything that fails is dropped and logged. That catches invented facts and invented numbers. It doesn't catch a real number given the wrong meaning (a per-km rate read as a bonus), so anything that changes money decisions also needs a human.
</details>

<details><summary>Q: Why not let the researcher update the rate cards automatically?</summary>
The rate cards drive the Auditor, and the Auditor tells workers they're owed money and drafts appeals. A wrong rate from a blog would make PayCheck accuse a platform of underpaying, and the worker would lose credibility on the appeal. In the live run, 3 of about 15 rate candidates had the right number with the wrong meaning. So rates are candidates with a quote and a link, and a person approves them.
</details>

<details><summary>Q: Why did you build page reading when the search API returns snippets?</summary>
Snippets are the first ~300 characters, usually the page's summary. The facts that matter (a 14-day deadline in section 22 of an Act) are deep in the page. So I read the top 3 pages and keep the paragraphs with the most words in common with the query. It's simple keyword overlap, not embeddings. It's cheap, needs no extra model, and was enough to surface the right sections of the Act.
</details>

<details><summary>Q: How did you test an agent that depends on web search and an LLM?</summary>
Both are injected. Tests pass a fake search that returns fixed sources and a fake client that returns a fixed JSON reply. That covers grounding, rejections, rate candidates, fallbacks, cache expiry and restart in 48 tests that run in under a second, with no network. The live behaviour was checked by hand with `scripts/research.py --demo`, and those results are in the table above.
</details>

### Open items carried forward
- [ ] Source quality isn't ranked: a `.gov.in` Act and an SEO blog count the same. Prefer official domains (`gov.in`, `nic.in`, `ilo.org`, the platform's own site) when the Advocate cites a law (Day 8).
- [ ] The notified Karnataka rules (Deccan Herald: complain within 7 days) are newer than our INDIA_MARKET notes. Re-check the escalation ladder dates before Day 8.
- [ ] Blinkit worker grievance channel not found (only customer complaints). Try a narrower query or the platform's own grievance policy PDF, as found for Swiggy.
- [ ] Each question takes ~90 s, mostly the reasoning model. The cache hides this in the demo; pre-warm with `--demo` before recording.
- [ ] Rate candidates aren't saved anywhere but the cache. Add a review step (print → approve → write to `rate_cards.json` with the source) if real rates are needed.
- [ ] Jina keyless is rate-limited (~20 pages/minute). Fine for the demo, not for many users.
- [ ] Carried from Day 6: fixed replies English-only, hash worker ids, queue status, real rate cards (now: candidates only), Nebius before Day 20.

---

## Day 8 — The Advocate (+ Day 7 rate-card follow-up) (Sep 29, 2026)

### What changed (files)
- **Day 7 follow-up, `src/paycheck/researcher.py`:**
  - `rate_problem(field, value, quote)` runs after the quote check. It finds each place the value is written in digits and rejects a **range** ("₹20 to ₹40", "₹6–10"), an **estimate** ("up to", "ranges from", "average", "about"), or the **wrong unit** for the field (`per_km` needs "per km" or "/km" right after it, `min_per_order` must not be followed by km or minutes, and so on). One clean mention is enough.
  - `source_kind(url)`: `official` (`*.gov.in`, `*.nic.in`, platform sites), `news` (a list of Indian newspapers), `other`. Facts and rates are sorted official → news → other. `kind` is computed from the URL in a validator, so briefs cached before today get it too.
  - `scripts/research.py` prints `[official]`, `[news]` or `[other]` next to each link.
- `data/escalation/karnataka.json` (new): the ladder. Each step has an address, how to file, the worker's window, the platform's deadlines, and a source URL for every number. The Board's 30-day window is marked `verified: false`.
- `src/paycheck/advocate.py` (new):
  - `load_ladder(state)`, `due_date()` (working-day counting), `clocks()` (every date that matters at a step).
  - `draft(report, ladder, step, history)`: the model writes the body, `body_problem()` checks it, `template_body()` is the fallback, and `_finish()` adds the address, legal basis and request from the ladder.
- `src/paycheck/auditor.py`: `AuditReport.issued_on` (payout end date or order date) starts the complaint clock.
- `src/paycheck/memory.py`: an `appeals` table (draft / filed / discarded, `filed_on`), `save_draft`, `file_appeal`, `discard_draft`, `appeals`, `set_queue_status` (a finding moves from `new` to `appealed`).
- `src/paycheck/orchestrator.py`:
  - New intents APPEAL, SEND, STATUS and ESCALATE. After an audit that finds money owed, the reply offers "Reply APPEAL". NO now throws away a pending draft first.
  - SEND counts only when it's the whole message.
- `tests/test_advocate.py` (new, 38 tests). `tests/test_researcher.py`: +31 tests. Tests: 179 → 210 (fix #3) → 248.
- README: "The Advocate" section, and a note in "The Rights Researcher" about rate checks and ranking. ROADMAP: Day 8 ticked. INDIA_MARKET: grievance deadlines corrected.

### Commands used
```bash
uv run pytest -q tests/test_researcher.py                          # new tests fail first
uv run python scripts/research.py rate_card --platform swiggy --refresh   # live check of fix #3
uv run pytest -q tests/test_advocate.py
printf '/truth swiggy_weekly_missing_bonus\nyes\nappeal\nsend\nescalate\nsend\nstatus\n' | uv run python scripts/chat.py --fresh
uv run pytest -q                                                   # 248 passed
```

### Results
**Rate checks, live (same web pages as Day 7):** every Day 7 misread is now rejected. Blinkit ₹25 is rejected as "a typical range". Swiggy `long_distance_pay=60` and `per_km=5` are ranges. Instamart ₹15 ("ranges from") is rejected. Three Swiggy candidates survive, each a single stated rule: ₹1 per minute of waiting after 8 minutes, and a minimum of ₹40 per order. All are still `[other]`, from blogs, and unverified.

**Advocate, live (Nemotron via NVIDIA build):** the model's complaint body passed the checks on both steps (₹600 only, no invented numbers, no law). The IDRC complaint got Section 22 and the kla.kar.nic.in link from the ladder. The mock payout ends on Sun 20 Sep, so on Sep 29 the 7-day IDRC window had already closed. The bot said so and told the worker to "file anyway and ask them to accept it late".

### Concepts and decisions explained

**1. Checking meaning, not just presence (fix #3)**
Day 7's grounding proved a number was on the page. It couldn't tell "₹6 per km" from "a ₹6 bonus". The fix doesn't try to understand the sentence. It looks at the few characters around the number. Is there a second number joined by "to" or a dash? Is there "up to" or "average" just before it? Is the right unit just after it (stopping at the next digit, so "₹30 per order and ₹5 per km" doesn't give the ₹30 a per-km unit)? These rules are cheap and predictable, and each one comes from a real misread. When in doubt it rejects, because a rejected candidate costs nothing and a wrong rate card costs the worker an appeal.

**2. Ranking sources**
For law, a `.nic.in` PDF of the bill beats a law-firm blog, which beats an SEO job site. The ranking is a domain list, not a model judgement, so it's explainable and testable. For rates it mostly shows that everything is `[other]`, which is itself useful: it tells the human reviewer to be suspicious.

**3. The deadline research changed the design**
The roadmap said "14-day response / 45-day resolution". Checking the notified Rules found a third deadline that matters more: the **worker** must complain to the IDRC within **7 working days**. A worker who spends a week on in-app support loses the right to go to the IDRC. So the Advocate shows the IDRC window from the very first (in-app) draft, and reminds the worker to move on after 2 days. Three sources gave three sets of numbers (Act, draft Rules, notified Rules), so every number sits in a JSON file with its source URL. The one number with only a secondary source (Board, 30 days) is shown as "about".

**4. Counting working days in the worker's favour**
We don't have Karnataka's holiday calendar. Rather than pretend, the count leans the safe way on each side. The **worker's** own windows count Saturdays as working days, so the date shown is never later than the real one. The **platform's** deadlines skip Saturdays, so PayCheck never calls a reply late before it is. The mistake on each side costs a day of margin, never a lost complaint or a false accusation.

**5. The model writes prose; code states the law**
A complaint that cites the wrong section or deadline hurts the worker. So the model's job is narrow: say what's wrong, with the audit's numbers. `body_problem()` rejects any ₹ amount not in the audit, a missing total, and any "Section 12", "Act, 2025" or link. The legal basis, address and "Action Taken Report within 14 working days" line come from the hand-checked ladder, and only the clauses that fit the finding are included (the deductions clause appears only for an unexplained deduction). This is the Explainer's pattern: the model rephrases, code owns the facts.

**6. Two different words for two different consents**
YES confirms a screenshot read, and SEND approves a complaint. If both used YES, a worker answering one question could approve the other. SEND also has to be the whole message, so "send history" is a history request. PayCheck can't submit anything itself (platforms have no complaint API), so SEND means "I'm filing this now". That's the moment the clocks start.

### Bugs / surprises and how they were fixed
- **The deadlines in our own notes were incomplete** (the 7-day filing window was missing). Found by re-checking before coding, not after. Corrected in INDIA_MARKET and the README.
- **The IDRC complaint cited the deductions clause for an unpaid bonus.** Seen in the live run. Legal-basis lines now carry `kinds`, and only matching ones are added. A test covers it.
- **Cached briefs had no `kind`.** A default of "other" would have mislabelled the government PDF. `kind` is now always derived from the URL in a validator.
- **My test expected "₹600.00"**, but `rupees()` was fixed earlier to print "₹600". The tests were wrong, not the code.

### Interview questions
<details><summary>Q: Your quote check passed a wrong rate. How did you fix it without another LLM call?</summary>
The misreads had patterns: ranges, hedges like "up to", and units that didn't match the field. So I added rules that look at the text right around the number: a second number joined by "to" or a dash means a range, a hedge word just before means an estimate, and the unit right after has to fit the field. It's deterministic and testable, and each rule comes from a real failure. A second model checking the first would cost time and could make the same mistake. When the rules can't tell, they reject, because a person reviews the candidates anyway.
</details>

<details><summary>Q: How do you handle legal deadlines when the sources disagree?</summary>
I treat them as data with provenance, not constants in code. Each deadline in the JSON ladder has a source URL, and anything with only a secondary source is marked unverified and shown to the worker as "about". I followed the most recent authority (the notified Rules over the draft) and wrote down the disagreement. Then I made the counting lean safe: the worker's windows come out early and the platform's deadlines come out late, so an error costs a day of margin and never a missed complaint.
</details>

<details><summary>Q: What stops the LLM from writing something harmful in an appeal?</summary>
It only writes the body, and code checks it before the worker sees it. Every rupee amount must appear in the audit, the total owed must be there, and it may not cite laws or links. If any check fails, a fixed template built from the same findings is used. The legal parts are added by code from a hand-checked file. And nothing goes anywhere until the worker reads it and replies SEND.
</details>

<details><summary>Q: Why is the human-approval word different from the confirmation word?</summary>
They're different consents with different stakes. YES says "you read my screenshot correctly", and SEND says "file this complaint in my name". With one word, a stale "yes" could approve a complaint the worker never read. SEND also only counts as the whole message, so it can't be triggered by accident inside a longer sentence.
</details>

### Open items carried forward
- [ ] Mock payouts are dated mid-September, so the IDRC window reads as closed. Re-date the demo screens (Day 23) so the story shows an open window.
- [ ] The worker's state is hard-coded to Karnataka. Ask it at onboarding (Day 11 WhatsApp).
- [ ] Complaint text is English (it goes to the platform). The chat lines around it are English too; translate those on Day 9.
- [ ] Welfare Board 30-day window: one secondary source. Find the notified Rules' text before the demo.
- [ ] Researcher facts aren't used in appeals yet. The legal basis comes from the hand-checked ladder, which is safer. Consider adding `[official]` facts that match the finding.
- [ ] No Karnataka holiday calendar. Deadlines lean safe but can be a day off.
- [ ] Carried: rate-card fix #1 (in-app rate-card screen as evidence, Day 10), Blinkit worker grievance channel, Nebius before Day 20.

---

## Day 9 — Hindi, Bengali, Kannada, and voice notes (2026-09-30)

### What changed (files)
- `src/paycheck/i18n.py` (new): a hand-written translation table for every fixed line (help, confirm, deadlines, ladder steps, how to file, the Explainer's fallback template) in Hindi, Bengali and Kannada. Also dates in each language, detecting the language from the script, and text prepared for speech ("₹1,250" → "1250 रुपये").
- `src/paycheck/voice.py` (new): `transcribe()` sends voice notes to Whisper through any OpenAI-compatible endpoint (Groq by default). `speak()` makes an `.m4a` with the Mac's Lekha, Piya and Soumya voices.
- `src/paycheck/orchestrator.py`: Hindi, Bengali and Kannada keywords, a new `unclear` intent, `Message.audio`, and `Reply.language/.speech/.heard`. Also switching the language from the script, and translating every reply.
- `evidence.py`, `explainer.py`, `advocate.py`: `confirmation_text`, `template_text` and `how_to_file` take a language. The Explainer prompt now says to write in the language's own script.
- `config.py`, `.env.example`: `ASR_BASE_URL / ASR_API_KEY / ASR_MODEL` (the key falls back to `GROQ_API_KEY`).
- `scripts/chat.py`: `/voice file` sends a recorded note, and `/speak text` has the Mac say it and sends that as a voice note. Replies to voice are played aloud (`--mute` turns this off).
- Tests: `test_i18n.py`, `test_voice.py`, `test_languages.py`. 248 → 399 (many are one check per translated line).

### Commands used
```bash
say -v '?' | grep _IN                      # which Indian voices this Mac has
say -v Lekha "..." -o hi.aiff && afconvert -f WAVE -d LEI16@16000 hi.aiff hi.wav   # test clips, no ffmpeg
uv run pytest -q
printf '%s\n' "/truth swiggy_weekly_missing_bonus" "/speak हाँ, सही है" "/speak भेजो" | uv run python scripts/chat.py --fresh --mute
```

### Concepts and decisions explained

**1. Why hand-translate instead of asking the model to translate every reply?**
Fixed lines carry the things that must not change: amounts, deadline dates, and the reply words (YES, SEND). A model could turn "Last day: Mon 28 Sep" into a different date, or drop "SEND", and nothing would notice. A table is checked once and never drifts. The tests enforce that every line has all three languages and the same `{placeholders}`, that reply words like SEND survive translation, and that a whole Hindi, Bengali or Kannada chat has no English sentence left (except the complaint). The model still writes the *report*, where free wording helps, and that text is already guarded by the ₹ check.

**2. gettext style: the English sentence is the key**
`tr("Hindi", "Dates I'm tracking:")`. Code reads the same as before, a missing translation falls back to English instead of crashing, and the ladder JSON didn't need a new schema: its step names and labels are looked up the same way. One Python detail: `tr(language, english, /, **values)` uses positional-only parameters. Without the `/`, a template with a `{language}` placeholder crashed with "got multiple values for argument 'language'".

**3. Test the speech tools before choosing them**
I made test clips with the Mac's own voices (no microphone or ffmpeg needed) and tried two transcribers:
- **Groq Whisper-large-v3**: Hindi and Kannada came back nearly word-perfect, Bengali with spelling slips, in about 0.5 s.
- **Nemotron Omni** (already our vision model): it did hear the audio, but it wrote *"Mira pichli haftika bunas nahi aya, hisab dikhao"*, Hindi in Latin letters. Neither the Hindi keywords nor the Hindi reports can use that.

So Whisper was chosen from evidence, not from a guess. For output, `say` has Hindi, Bengali and Kannada voices and can write `.m4a`, which WhatsApp accepts. A round trip (text → voice → Whisper) was understandable in all three languages.

**4. The live run found what unit tests couldn't**
- A one-word **"भेजो" came back as Korean "비죠"**, and spoken Kannada was detected as **Telugu**. Short clips give Whisper too little to guess the language from. Fix: once the worker has a language, pass it to Whisper. Guessing is only used while they're on English, so a first Hindi voice note still switches them.
- A spoken "YES" comes back as **"येस"**. The keywords now include English command words as Whisper writes them in each script.

**5. Ambiguous consent is asked again, not guessed**
"सही नहीं है" (not correct) starts with a yes-word, and before today it counted as YES. Now a yes-word next to a no-word returns `unclear`: "please reply YES or NO". The reading stays pending. Guessing either way is worse: a false YES audits a misread, and a false NO throws away a good one.

**6. Voice safety: show what was heard**
Every reply to a voice note starts "🎤 I heard: …". YES and SEND work by voice, but the worker can see exactly what was understood. SEND still has to be the whole message, so "हाँ भेज दो" confirms a screenshot but never approves a complaint (there's a test for that).

**7. What gets spoken**
`Reply.speech` is the text, minus bullets and emoji, with ₹ amounts as words. The draft complaint is *not* read aloud, since nobody wants an English complaint read to them in a Hindi voice. They hear the instructions around it.

**8. Follow the worker's script**
Someone who writes "हिसाब दिखाओ" wants Hindi, so the language switches, with a one-line note on how to switch back. Latin letters ("hisaab") switch nothing, because they could be English. One exception: Marathi uses Devanagari too, so a Marathi worker writing in Devanagari stays on Marathi.

### Bugs / surprises and how they were fixed
- `tr()` crashed on `{language}` placeholders → made its first parameters positional-only.
- Whisper heard a one-word SEND as Korean and Kannada as Telugu → the worker's language is passed as a hint.
- "YES" said aloud became "येस" → added to the keywords.
- "सही नहीं है" used to count as YES → new `unclear` intent.
- The model's Hindi report wrote "पayout" (mixed scripts) → the prompt now says to use the language's own script. It still writes "₹600.00" sometimes. The ₹ check allows it, but it looks odd.
- My leak test flagged "In-app support" inside the escalated **complaint**, which is meant to be English. The test was wrong: it stripped only the first complaint's text.

### Interview questions
<details><summary>Q: How do you localize an LLM product without the model changing facts?</summary>
I split the text in two. Free-form explanations are written by the model in the target language, and code checks every rupee amount against the audit. Fixed text that carries facts (dates, deadlines, amounts, the words to reply with) comes from a hand-translated table filled in by code. Tests make sure every line exists in every language with the same placeholders, and that a full chat in Hindi has no English left.
</details>

<details><summary>Q: How did you choose the speech-to-text model?</summary>
I made test clips in all three languages with the OS's own voices and ran them through the candidates. Whisper-large-v3 gave the right script and near-exact words in about half a second. Nemotron Omni heard the audio but wrote Hindi in Latin letters, which my keyword router can't use. Then a live end-to-end run showed a problem the clip test missed: one-word replies get detected as the wrong language. So the worker's known language is passed to Whisper as a hint.
</details>

<details><summary>Q: Is it safe to let a voice note approve an action?</summary>
Only with guardrails. Every voice reply echoes the transcript, so a mishearing is visible. The approval word must be the whole message, and it is a different word from ordinary confirmation. Mixed answers like "yes, not correct" are asked again, not guessed. And PayCheck never files anything itself: SEND means the worker has decided to file, and only then do the deadline clocks start.
</details>

<details><summary>Q: What's the trade-off in passing a language hint to Whisper?</summary>
Hints fix short clips ("भेजो" stops being Korean), but a Hindi-set worker who suddenly speaks Kannada gets Kannada words forced into Hindi script. I chose to favour the common case: short replies in the language the worker already uses. Switching languages is still possible by typing the language name, and the language names also work written in other scripts ("कन्नड़").
</details>

### Open items carried forward
- [ ] **Native-speaker review** of the Hindi, Bengali and Kannada tables before the demo (Day 23). They're my translations, and Bengali and Kannada especially need a check.
- [ ] Switching language **by voice** away from a non-English language is unreliable (Hindi-hinted Whisper heard "कन्नड़" as "कनर"). Typing works. Maybe detect first when the hinted transcript matches no keyword.
- [ ] Finding details in the Explainer's *fallback* template are still English (the Auditor writes them). The model's report is fully translated.
- [ ] The model sometimes writes "₹600.00". Consider giving it pre-formatted amounts.
- [ ] Spoken replies need a server voice for deploy (Day 20): `say` is macOS only. WhatsApp voice notes (Ogg/Opus) go straight to Whisper, no conversion needed.
- [ ] Bengali transcription is the weakest (spelling slips such as "হিশাব" are in the keywords). Watch it with real riders.
- [ ] Carried: rate-card fix #1 (Day 10), re-date demo screens (Day 23), worker's state at onboarding (Day 11), Board 30-day source, Nebius before Day 20.

---

## Day 10 — Full-pipeline tests, and the worker's own rate card (2026-10-01)

### What changed (files)
- `src/paycheck/schemas.py`: `RateCard` moved here from the Auditor (so the Evidence agent can build one without a circular import), split into `RateRules` (the rules), `RateCard` (rules + platform + date + source) and `RateCardScreen` (what the model reads: the start date is optional, and there's no source field).
- `src/paycheck/evidence.py`: a third screen type, `rate_card`. The prompt describes it, and `rate_card_result()` turns the reading into a `RateCard` with the source written by code. A screen with no rates becomes `unknown`. With no start date, the card counts from the day it was sent, with a warning. `confirmation_text` lists the rules.
- `src/paycheck/memory.py`: a `rate_cards` table, one row per worker, platform and start date (sending the same card again replaces it).
- `src/paycheck/auditor.py`: `with_worker_cards()`. Also a ₹0 deduction row is no longer an "unexplained deduction".
- `src/paycheck/orchestrator.py`: YES on a rate card saves it instead of auditing. Audits use the worker's cards.
- `src/paycheck/i18n.py`: the new lines and a help bullet in Hindi, Bengali and Kannada.
- `scripts/make_mock_screenshots.py`: a new mock `swiggy_rate_card` (5 free waiting minutes, then ₹1.50/min, different from the illustrative card on purpose). The existing PNGs came out byte-identical.
- `scripts/chat.py` (`/truth swiggy_rate_card`), `score_evidence.py`, `audit_mocks.py`, `test_explainer.py`: know about the new kind of screen.
- `tests/test_pipeline.py` (new): 21 tests. 407 → 428.

### Commands used
```bash
uv run python scripts/make_mock_screenshots.py && git status --short data/    # only the new screen changed
uv run python scripts/extract.py data/mock_screens/swiggy_rate_card.png       # live Nemotron read
uv run python scripts/score_evidence.py --provider nvidia                     # accuracy regression check
printf '/truth swiggy_rate_card\nyes\n/truth swiggy_order_wait_unpaid\nyes\nhistory\n' | uv run python scripts/chat.py --fresh --mute
uv run pytest -q
```

### Concepts and decisions explained

**1. What "integration test" means here**
Unit tests check one agent with its neighbours faked. `test_pipeline.py` fakes only what costs money or needs the network, the models, and runs everything else for real. The mock PNGs go through the real image-quality guard, two reads, the sanity checks, the YES step, the Auditor, the template Explainer and Advocate, and a SQLite **file**, and then a *new* Orchestrator on the same file stands in for a server restart. The fake vision model answers with the ground truth of whichever image it receives, so a failure means the pipeline is wrong, not the model.

**2. Rate-card fix #1: whose rules?**
The Auditor was only as good as `data/rate_cards.json`, and those cards are illustrative. The best source a single worker has is the rate card screen in their own app. So now:
- The worker sends that screen. The Evidence agent reads it, and the worker confirms it with YES, the same gate as for a payout.
- **The source is written by code**: "Swiggy app rate card screen, sent by the worker on 1 Oct 2026". The model's JSON has no `source` field, and a test checks that a model claiming "Labour Department notification" is ignored. Where a rule came from is exactly what a complaint will be judged on.
- **Replace, don't merge.** A worker's own cards replace the built-in ones for that platform. If they were mixed, an illustrative ₹25 followed by the app's real ₹20 would look like a "rate cut" that never happened. Rate changes are only measured between two cards from the same source.
- **Per worker.** One rider's card doesn't change another rider's audit: rates differ by city, and one misread mustn't spread. Pooling cards comes later, with Collective (Day 17).
- **No start date shown → from today, and the worker is told.** Back-dating would be a guess, and older payouts keep using the built-in card.

**3. A mock that proves which card was used**
The mock card has 5 free waiting minutes at ₹1.50/min, while the illustrative card has 10 at ₹1. The same order is then owed ₹33 with the worker's card and ₹17 without. One number shows which card the Auditor used. The test also checks that a second rider, without the card, still gets ₹17.

**4. Regression check after changing a prompt**
Adding a screen type changed the system prompt every screen sees, so I re-scored all screens: **96.7% (89/92)** against 97.6% (83/85) before. The rate card was perfect. The two new misses (Zepto earnings, a Blinkit "None ₹0" row read as a deduction) didn't repeat when I re-read those screens: Zepto was perfect twice, Blinkit once out of two. That's the run-to-run noise from Day 2, not the prompt. The live app reads twice and flags disagreements. The Blinkit miss still led to a small fix: a ₹0 deduction is never a finding.

### Bugs / surprises and how they were fixed
- Circular import risk: the Evidence agent needed `RateCard`, which lived in the Auditor, and the Auditor imports the Evidence agent. Fixed by moving it to `schemas.py`, the shared layer.
- My first pipeline test said "no ⚠ warnings on a perfect read". It failed on Instamart, where the warning is correct (the screen really doesn't add up). The test now expects a warning on exactly that screen.

### Interview questions
<details><summary>Q: How do you test a multi-agent pipeline without paying for model calls?</summary>
Fake only the model and keep everything around it real. My fake vision model looks at which image it was sent and answers with that image's ground truth, so the real image checks, double read, validation, confirmation step, audit, memory and restart all run. Model quality is measured separately, by a scoring script against the same ground truth. That keeps the two kinds of failure apart: "the pipeline is wrong" versus "the model misread".
</details>

<details><summary>Q: Where should a rule's provenance come from in an LLM system?</summary>
From code, never from the model. The model reads the numbers off the screen, and code attaches where they came from (which app screen, sent by the worker, on which date). If the model could write the source, it could label a misread as an official notification, and the complaint built on it would cite something false.
</details>

<details><summary>Q: Why didn't you merge the worker's rate card with your built-in one?</summary>
Because comparing cards from different sources produces fake signals. My Auditor reports a "rate cut" when one card replaces another. Mixing an illustrative card with a real one would report a cut that never happened. So a worker's own cards replace the built-in ones for that platform, and changes are only measured within one source.
</details>

### Open items carried forward
- [ ] Evidence **warnings** ("the numbers don't add up", "no start date") are still English in the confirmation message. The lines around them are translated.
- [ ] Incentive screens (weekly targets shown in the app) could be read the same way, to check a payout that doesn't repeat what was promised.
- [ ] Nemotron still has run-to-run noise on the Zepto and Blinkit screens. Two reads catch it, but a third read on disagreement might be worth it.
- [ ] Carried: native-speaker review (Day 23), server voice (Day 20), re-date demo screens (Day 23), Nebius before Day 20.

---

## Day 11 — WhatsApp (2026-10-01)

### What changed (files)
- `src/paycheck/channel.py` (new): the part every chat app shares. `Incoming` (one received message), a `Channel` protocol (fetch media, send text, send voice), `respond()` (download → Orchestrator → split → send → speak), `Seen` (drops redelivered ids) and `split()` (long replies cut at line breaks).
- `src/paycheck/whatsapp.py` (new): the WhatsApp Cloud API. `verify_signature()`, `parse_webhook()`, and a `WhatsApp` client: media in two calls (id → URL → bytes), text, and audio (upload, then send by id).
- `src/paycheck/main.py`: `GET /whatsapp` (Meta's one-time verification) and `POST /whatsapp` (signature check → 200 at once → background `respond`). `/health` says whether WhatsApp is configured.
- `config.py`, `.env.example`: `WHATSAPP_TOKEN / _PHONE_NUMBER_ID / _VERIFY_TOKEN / _APP_SECRET / _API_VERSION`.
- `i18n.py`: "Sorry, something went wrong on my side" in all three languages.
- README: a "WhatsApp" section with the six setup steps.
- `tests/test_whatsapp.py` (new): 28 tests. 428 → 457.

### Commands used
```bash
uv run pytest -q tests/test_whatsapp.py --durations=4      # found a test making a real LLM call
WHATSAPP_VERIFY_TOKEN=vt WHATSAPP_APP_SECRET=sec uv run uvicorn paycheck.main:app --port 8765 &
curl "localhost:8765/whatsapp?hub.mode=subscribe&hub.verify_token=vt&hub.challenge=4242"   # → 4242
SIG=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac sec | awk '{print $NF}')          # sign like Meta
curl -X POST localhost:8765/whatsapp -d "$BODY" -H "x-hub-signature-256: sha256=$SIG"      # → 200
```

### Concepts and decisions explained

**1. A channel layer, so the Orchestrator never knows it's WhatsApp**
Since Day 6 the Orchestrator has taken a `Message` and returned a `Reply`. Day 11 adds a thin layer that does what every chat app needs: download the media, call the Orchestrator, split the reply to the app's limit (4096 characters on WhatsApp), and speak it back if the worker spoke. A channel is anything with `fetch_media`, `send_text` and `send_voice` (a `typing.Protocol`, so no inheritance). Telegram or SMS would be one more small class, and the tests use a `FakeChannel` with the same three methods.

**2. Webhooks: answer fast, work later**
Meta posts each message to the webhook and expects a quick 200. Reading a screenshot takes 20–50 s (two model reads), and Meta resends a webhook it thinks failed. So the handler only checks the signature and queues the work in FastAPI's `BackgroundTasks`. Because of the resends, every message id is remembered (`Seen`, a bounded `OrderedDict`), so a resent **YES or SEND is never counted twice**. That matters most for SEND, which starts legal deadline clocks.

**3. Signature check, and failing closed**
Anyone who finds the webhook URL could post "SEND" as any phone number. Meta signs each body with the app secret (`X-Hub-Signature-256: sha256=HMAC(body)`), and the server recomputes it over the **raw bytes** (not re-serialised JSON) and compares with `hmac.compare_digest`, which takes the same time whether the strings match early or late. With no secret configured the webhook returns 503 and accepts nothing. Verification fails closed the same way: an empty verify token never matches.

**4. Every failure still answers the worker**
A failed media download, an Orchestrator crash, or a missing voice all end in a reply: "please try again" in the worker's language, or the text without the voice note. Silence on WhatsApp looks like the app ignored you.

**5. One message at a time (for now)**
The Orchestrator and its single SQLite connection were written for one message at a time, and background tasks run on a thread pool. So `bot.handle` runs under one lock, while downloads and sends happen outside it. Enough for the demo. Per-worker locks and a connection per thread belong to hardening (Day 21).

### Bugs / surprises and how they were fixed
- **A test silently called the real LLM.** The WhatsApp end-to-end test took 15 s. `--durations` showed why: my test bot faked the Explainer but not the Advocate, so APPEAL drafted with live Nemotron. It passed, which is why it was easy to miss. Fixed by faking the drafting model too. The whole suite is back to about 3 s, with no network.
- **My smoke-test signature was empty.** macOS's LibreSSL prints only the hex for `openssl dgst -hmac`, so `awk '{print $2}'` gave nothing and the server (correctly) said 401. `awk '{print $NF}'` works with both OpenSSL and LibreSSL.
- `split()` first sent a very long line *before* the text that came ahead of it. Rewritten to flush what it has before hard-cutting, with a test that the order survives.

### Interview questions
<details><summary>Q: How do you make a webhook handler safe against retries?</summary>
Make it idempotent. The provider will deliver the same event more than once, so remember each event's id and skip repeats. Here that matters because one message ("SEND") approves a complaint and starts legal deadline clocks. And acknowledge quickly and do slow work in the background, so the provider has fewer reasons to retry.
</details>

<details><summary>Q: Why verify the webhook signature on the raw body?</summary>
The HMAC is computed over the exact bytes the provider sent. Parsing the JSON and serialising it again can change spacing or key order, so the check would fail on genuine requests or, worse, tempt you to switch it off. I also compare in constant time and refuse everything when no secret is configured.
</details>

<details><summary>Q: How would you add Telegram?</summary>
Write one class with `fetch_media`, `send_text` and `send_voice` and one webhook route that turns Telegram's update into `Incoming`. Routing, memory, audits, languages and voice are all in the channel-agnostic layer and the Orchestrator, so none of that changes.
</details>

### Open items carried forward
- [ ] **Live test on a real phone**, deferred to a later day (Day 15 buffer or Day 20 deploy): needs the Meta developer account, a test number and a tunnel (README → WhatsApp). Everything up to Meta's servers is tested.
- [ ] The temporary access token lasts 24 hours. For the demo and deploy (Day 20), make a system-user token.
- [ ] Spoken replies are `.m4a` (WhatsApp shows them as audio files). A real voice-note bubble needs Ogg/Opus: convert when the server voice arrives (Day 20).
- [ ] The phone number is the `worker_id` in SQLite. Hash or encrypt it during hardening (Day 21, PII).
- [ ] Per-worker locks and per-thread SQLite connections (Day 21). The `Seen` set is in memory, so a restart forgets it (fine while Meta's retries are minutes apart).
- [ ] The worker's **state** at onboarding is still fixed to Karnataka, the only ladder written so far. Ask for it once a second state's ladder exists.

---

## Day 12 — GPS shift logger (2026-10-03)

### What changed (files)
- `src/paycheck/gps.py` (new): `Point`, `Event`, `Leg`, `Trip`, `Shift` models and the arithmetic: haversine distance, `clean()` (drops inaccurate fixes and jumps), `path()` (adds up distance and ignores jitter), `leg()` (the ride between two taps), and `trips()` / `shifts()` (taps + points → per-order pickup km, drop km, waiting minutes).
- `src/paycheck/shift.py` (new): the API under `/api/shift` (`me`, `consent`, `sync`, `shifts`, `DELETE data`), Bearer-token auth, and the static web app mounted at `/shift`.
- `src/paycheck/web/shift/` (new): `index.html`, `app.js` (consent screen, shift and order buttons, GPS watch, offline queue, wake lock, all text in 4 languages), `sw.js` (service worker), `manifest.webmanifest`, `icon.svg`.
- `memory.py`: tables `shift_links` (hashed secret), `shift_consent`, `gps_points`, `gps_events`, and the methods for them.
- `orchestrator.py`: new **TRIPS** intent → private link. `i18n.py`: the link reply and a new help line, in Hindi, Bengali and Kannada.
- `main.py` mounts the router and the app. `config.py` / `.env.example`: `PUBLIC_URL`.
- `tests/test_gps.py` (16) and `tests/test_shift.py` (20). 459 → 495.

### Commands used
```bash
uv run pytest -q tests/test_gps.py tests/test_shift.py
node --check src/paycheck/web/shift/app.js            # the JS has no test suite; at least it parses
uv run python demo_server.py demo.db Hindi             # scratch DB, prints a link token
curl -X POST localhost:8765/api/shift/sync -H "Authorization: Bearer $T" -d '{"points":[]}'   # → 403 before consent
curl localhost:8765/api/shift/shifts?days=2 -H "Authorization: Bearer $T"                     # → km and wait per order
uv build --wheel   # checked the web files ship inside the package
```

### Concepts and decisions explained

**1. Why log the worker's own trips at all**
Platforms pay per km and per minute of waiting, but the payout screen only shows the platform's own numbers. Until now the Auditor could only check a payout against itself and the rate card. With the rider's own record of where they went, Day 13 can ask a new question: *was I paid for the distance I actually rode, and for the time I actually waited?* That's the "algorithmic wage theft" riders complain about most, and the platform's own screen can never show it.

**2. Taps, not guesswork**
A GPS track alone doesn't say when an order started or where the restaurant was. Guessing it from stops and speeds would be fragile. So the rider taps four big buttons per order: accepted, at the restaurant, picked up, delivered. Those four times split the track into exactly what an `Order` already has: `pickup_distance_km` (accepted → restaurant), `drop_distance_km` (picked up → delivered) and `wait_minutes` (restaurant → picked up). One tap per stage is cheap for a rider who already taps the same moments in the platform app.

**3. Numbers that err low**
Phone GPS is noisy, and an inflated claim would lose a complaint and the rider's credibility. So every choice rounds against the rider:
- fixes with accuracy worse than 50 m are dropped;
- a fix implying more than 120 km/h is a jump, and dropped;
- moves under 15 m are jitter (a parked phone "walks" a few metres), so they add nothing;
- a hole in the track (no fix for 60 s while the position moved more than 200 m) is bridged with a straight line, which is shorter than any road, and the leg is marked `complete: false`;
- km round **down** to 0.01, and minutes round down.

If PayCheck says "you rode at least 3.38 km", that is defensible. Day 13 should only use complete legs as evidence.

**4. Consent, enforced on the server**
The consent screen says what is recorded, why, who sees it and how to stop, in the worker's language. But a screen is only a promise, so the server checks it too: `/sync` returns 403 to anyone who hasn't agreed to the **current** consent version. If the text changes, the version goes up and everyone is asked again. Withdrawing deletes every point and tap (`DELETE /api/shift/data`). And the phone, on a 403, throws away whatever it had queued, so nothing logged after consent was withdrawn (say, on another phone) is ever sent.

**5. A link with a secret, instead of a login**
Riders already talk to PayCheck on WhatsApp, and their phone number is their identity there. A password would be one more thing to forget. So **TRIPS** sends a link holding a random secret (`secrets.token_urlsafe(24)`, 192 bits):
- The secret sits in the **#fragment** (`/shift/#t=…`). Browsers never send the fragment to the server, so it doesn't land in server logs, proxies or Referer headers. The page reads it, saves it, and removes it from the address bar.
- The page sends it as `Authorization: Bearer …`.
- The database stores only its **SHA-256 hash**, so a leaked database opens no one's trips. A fast hash is fine here: unlike a password, the secret is long and random, so there's nothing to brute-force.
- Sending TRIPS again replaces the hash, which turns the old link off. That covers a lost phone or a link shared by mistake.
- The bot's voice reply never reads the link aloud.

**6. Offline first, and safe to resend**
Riders lose signal in basements, lifts and dark stores. The page queues points and taps in `localStorage` and sends them every 20 s, and again when the connection comes back. It drops only what the server confirmed, since more may have been queued while the request was out. Resends are harmless because points are keyed by `(worker, time)` and taps by an id the phone made (`INSERT OR IGNORE`), so the API is **idempotent**. The service worker caches the page network-first: online riders get the newest version, offline riders still get a page. The API is never cached.

**7. A separate SQLite connection for GPS**
A screenshot read holds the bot's lock for 20–50 s. A GPS upload shouldn't wait behind it, so the shift API has its own `Memory` connection to the same file. SQLite handles two connections to one file safely (file locks). A lock keeps this connection to one thread at a time.

**8. What a web app can't do**
A browser only gets GPS while the page is visible. When the screen locks, tracking stops. The page asks for a **Screen Wake Lock** during a shift and tells the rider to keep it open. A native Android app with a foreground service would track in the background. The PWA is a deliberate trade: nothing to install from a store, it works on any phone, and it's honest about the gap. Holes in the track are detected and flagged, never silently undercounted.

### Bugs / surprises and how they were fixed
- **Two of my test expectations were wrong; the code wasn't.** I'd guessed MG Road → Majestic at ~4.3 km as the crow flies. It's 3.8 km. I replaced the guess with a fact that can be checked (1° of longitude on the equator = 111.195 km). The "anchor" test compared against a leg that itself picked up an earlier anchor fix. It now computes the expected distance directly from the fixes it should use.
- **A midnight flake, caught before it happened.** The API tests logged an order 10 minutes in the past and asked for "today's" shifts. Between 00:00 and 00:10 IST that order is yesterday's. The tests now ask for two days.
- **No browser here to look at the page.** Chrome isn't installed and the built-in browser can't reach a server started in the shell. So I checked the JS parses (`node --check`), that every key the page uses exists in all four languages with the same placeholders, and I replayed the page's exact API calls with curl against a running server. The page itself still needs a look on a real phone.

### Interview questions
<details><summary>Q: How do you get reliable distance from noisy phone GPS?</summary>
Filter, then measure conservatively. Drop fixes whose reported accuracy is poor, drop physically impossible jumps (a speed check), and ignore sub-15 m moves so a parked phone's jitter doesn't add distance. Then sum great-circle (haversine) distances. Where the track has a hole, bridge it with a straight line, which underestimates, and flag the leg as incomplete. For a wage claim, an underestimate you can defend beats an accurate-on-average number that sometimes overclaims.
</details>

<details><summary>Q: Why put the token in the URL fragment, and why hash it?</summary>
The fragment never leaves the browser. It isn't sent in the request, so it doesn't end up in access logs, proxies or Referer headers. Hashing means the database holds no usable secrets. SHA-256 without a salt is fine because the token is 192 random bits. Slow, salted hashes (bcrypt, argon2) exist to protect low-entropy passwords from guessing, and there's nothing to guess here.
</details>

<details><summary>Q: How do you make an offline-capable sync endpoint safe to retry?</summary>
Give every record a client-side identity (here, a timestamp for points and a UUID for taps), make the server insert idempotent (`INSERT OR IGNORE` on that key), and have the client delete only what the server acknowledged. Then a timeout, a duplicate send or a page reload mid-request can never double-count a tap.
</details>

<details><summary>Q: Consent is a UI screen. How do you make it real?</summary>
Enforce it where the data lands: the server stores which consent version each worker agreed to and refuses uploads otherwise. Version the text so a change re-asks everyone. Make withdrawal delete the data, not just hide it, and have the client discard its unsent queue when the server says consent is gone.
</details>

<details><summary>Q: Why a PWA and not a native app?</summary>
Reach and speed: one link from WhatsApp, no app store, works on cheap Android phones, and it was buildable in a day. The cost is background tracking: browsers stop GPS when the screen locks. I mitigate with the Wake Lock API and by detecting and flagging gaps. If riders adopt it, a native Android wrapper with a foreground location service is the next step.
</details>

### Open items carried forward
- [ ] **Try it on a real phone** (needs the https tunnel, the same one as the WhatsApp live test: Day 15 or 20). Check the consent screen and buttons in Hindi in sunlight, and how long a shift drains the battery.
- [ ] **Day 13:** match logged trips to payout orders (order number if typed, otherwise time), and compare GPS km and wait with paid km and wait. Use only `complete` legs as evidence.
- [ ] Batched orders (two orders on one ride) are one-at-a-time for now. The data model already allows overlapping trips. The UI needs a "+ add another order" button.
- [ ] GPS points are personal data: add a retention limit (e.g., delete raw points after 90 days, keep per-trip totals) during hardening (Day 21).
- [ ] Native-speaker check of the new Hindi/Bengali/Kannada strings (with the rest, before Day 23).

---

## Days 13–14 — GPS evidence in the Auditor, and the Coach (2026-10-05)

### What changed (files)
- `src/paycheck/auditor.py`: `match_trip()` (which logged trip is this order), `_gps_checks()` and two new finding kinds, `km_undercounted` and `wait_undercounted`. `audit()` takes the worker's trips. The distance rule moved into `_distance_due()` so the screen check and the GPS check share it.
- `src/paycheck/gps.py`: each `Trip` now keeps `restaurant`, the fix nearest the "at the restaurant" tap, so the Coach knows the area.
- `src/paycheck/coach.py` (new): `coach()` → net ₹/hour after fuel by time slot and pickup area. `engagement_days()` → days per app this financial year. `coach_text()` / `days_text()` word them in the worker's language.
- `data/social_security.json` (new): 90/120 days, how a day counts, e-Shram details, with sources. `data/zones/bengaluru.json` (new): 17 approximate area centres.
- `memory.py`: an `orders` table. Every confirmed order is stored, because the Coach needs each order's pay. `orchestrator.py`: the audit gets the last day's trips. New **EARNINGS** and **DAYS** intents. `config.py` / `.env.example`: `FUEL_COST_PER_KM`. `i18n.py`: help lines and 21 new lines, in Hindi, Bengali and Kannada.
- `tests/test_gps_audit.py` (17), `tests/test_coach.py` (22). 495 → 555.

### Commands used
```bash
uv run pytest -q tests/test_gps_audit.py tests/test_coach.py
uv run pytest -q                       # 555 passed
uvx pyflakes src/paycheck/coach.py ... # no linter in the project; checked for unused imports
```

### Concepts and decisions explained

**1. Matching a screenshot to a logged trip: be sure, or don't**
An order screenshot and a GPS trip are two records of the same delivery, made by different systems. If the rider typed the order number into the shift logger, that's an exact match. Otherwise the only link is time: the screen's "completed at" and the "delivered" tap should be within a few minutes. Riders often deliver two orders 10 minutes apart, so time alone can be ambiguous. A wrong match would claim money for another order's ride, so a time match counts only if **exactly one** trip on that platform was delivered within 5 minutes. Two candidates means no match, and the audit runs as before. This is precision over recall: missing a claim costs the rider a few rupees, while a wrong one costs them their credibility.

**2. A margin for honest differences**
Platforms pay for a map route. A rider may ride a bit further for good reasons: one-way streets, a closed road, a gate at the back of a building. So more GPS km than paid km isn't automatically underpayment. A finding needs a gap over **0.5 km and over 10%**. For waiting, the taps are by hand, so the gap must be at least **2 minutes**. The GPS numbers themselves already err low (Day 12), so whatever passes both filters is a conservative claim.

**3. Never claim the same rupee twice**
The screen can already show a shortfall (say it counts 4 km and pays for 3), and the GPS can show more (6 km ridden). The old check claims the screen's gap. The GPS check claims only **what is due for the GPS km, minus the larger of what was paid and what the screen's own km were due**. The two findings add up to exactly "due for the km ridden − paid", and a test checks that sum. This matters because `total_owed` goes into a complaint.

**4. The Coach's honest hour**
"₹ per hour" depends entirely on what counts as an hour. Counting only accepted → delivered makes every rider look rich, because it leaves out the 20 minutes they waited for the order. So each order owns the time from the **previous delivery** (or the shift start) to its own delivery, and fuel for **every km in that time**, including riding back toward the restaurants. Idle time after the last order of a shift belongs to no order and is left out (that's in the text). Orders the phone logged but whose pay PayCheck never saw are **left out and counted** ("1 order had no screenshot"), not guessed. Their time still moves the "previous delivery" forward, so it isn't added to the next order.

**5. Don't crown a winner on two data points**
A "best time to ride" built from one lucky order is noise. The Coach names a best slot only when at least two slots have 3+ orders each. Before that it shows the numbers with their order counts, so the rider can judge.

**6. Social security: count what you can see, and say so**
From the Social Security (Central) Rules, 2026 (notified 8 May 2026): a gig worker qualifies with **90 days with one aggregator or 120 across aggregators** in a financial year. A day counts if they earned **any** amount, and three apps on one day count as **three** days. That last rule is why the counter keys on (app, date) pairs, not dates. PayCheck only sees days with a logged trip or an order screenshot, so its count is a floor, and the reply says the app's own count may be higher. The thresholds live in a sourced JSON file, like the escalation ladder, so a rule change is a data edit, not a code change.

**7. Zones without a map service**
To group earnings by area, I need "Koramangala", not raw coordinates. A geocoding API would mean a key, a cost and sending riders' locations to a third party. Instead, `data/zones/bengaluru.json` lists 17 well-known area centres. A pickup is named after the nearest centre within 3 km, otherwise "elsewhere". It's approximate on purpose: good enough to compare areas, with no data leaving the server.

### Bugs / surprises and how they were fixed
- **My test helper rode 10× too far.** The first Coach test said ₹-8/hour over 3.5 hours for a 4 km order. The bug was in the test's `Rider.ride()`: 300 GPS fixes per km instead of 30. The Coach was right about the data it was given. Lesson: when a test fails with absurd numbers, check the fixture before the code.
- **A day off looked like idle time.** My first "lunch vs dinner" test had the rider wait 7 hours between orders *inside one shift*, which (correctly) made dinner look terrible. Ending the shift and starting a new one fixed the scenario. It's also a good reminder for riders: end the shift in the logger when you stop.
- **₹-7 printed as ₹7.** `rupees()` shows the absolute value (it was built for amounts owed). A slow, long ride can cost more fuel than it pays, so the Coach adds the minus sign itself.
- **The area I expected was wrong.** I assumed a pickup 5 km north of Koramangala was "elsewhere". It's within 3 km of the Indiranagar centre. The test now says Indiranagar.

### Interview questions
<details><summary>Q: How do you join two records of the same event from different systems without a shared key?</summary>
Use an exact key when there is one (here, the order number the rider typed). Otherwise use a window on a shared attribute (delivery time, same platform) and require the match to be unique. If two records fit, refuse to guess. Decide which error is worse: here a false match puts a wrong amount in a legal complaint, so precision beats recall.
</details>

<details><summary>Q: Two checks can find the same underpayment. How do you avoid double counting?</summary>
Make the second check claim only its increment. The GPS finding is `due(GPS km) − max(paid, due(screen km))`, so the screen finding plus the GPS finding always add up to `due(GPS km) − paid`. And write a test that sums them, because `total_owed` goes into the complaint.
</details>

<details><summary>Q: How did you define "earnings per hour" for a gig worker?</summary>
Time includes the wait for the order: each order owns the time since the previous delivery or the shift start. Fuel covers every km in that window, including dead-heading. Orders with unknown pay are excluded and counted, not estimated. Idle time after the last order of a shift is left out, and the text says so. The definition matters more than the arithmetic, because the "on-order time only" version overstates pay by a lot.
</details>

<details><summary>Q: Why keep legal thresholds in a JSON file?</summary>
They're facts with sources and dates, not logic. A file can carry its sources, can be reviewed by someone who doesn't read Python, and can change when the rules change (the 2026 Central Rules replaced the draft) without touching tested code. It's the same pattern as the Karnataka escalation ladder.
</details>

### Open items carried forward
- [ ] English plural: "1 orders" in Coach rows. Needs a singular variant (and its translations).
- [ ] The days counter is a floor. A weekly statement says how many orders, not which days, so it can't add days. If riders send daily payout screens later, count those too.
- [ ] Statements with a per-order list could be matched to trips one order at a time. For now the GPS check runs on order screens only.
- [ ] Batched orders: the Coach starts an overlapping order no later than its "accepted" tap. That's untested on real data, which needs the "+ add another order" button (Day 12 open item).
- [ ] `FUEL_COST_PER_KM` is one number for everyone. Per-worker (petrol bike, EV, bicycle) belongs in onboarding.
- [ ] Zones are Bengaluru only, and approximate.

---

## Days 16–17 — A simulated city, and Collective Insights (2026-10-06)

### What changed (files)
- `src/paycheck/simulate.py` (new): 200 seeded Bengaluru riders over 12 weeks. Each order is paid by the rate card, possibly underpaid by a planted issue, then audited by the **real** `audit_order` with the `Trip` the rider's phone would have logged. Returns the pool and the ground truth (`Planted`: orders hit, riders hit, ₹ really taken).
- `src/paycheck/collective.py` (new): `Contribution` (one anonymised audit), `contribution()` (audit → pool record), `rate_impacts()`, `patterns()` + `onset()`, `insights()`, and `brief()` (the plain-English evidence).
- `coach.py`: the per-order time/km/area logic moved into `spans()`, so the Coach and the Collective share one definition of an order's hour. `coach()` now just adds spans up.
- `auditor.py`: `worse_terms()` describes what got worse between two rate cards, so the Auditor and the Collective use the same words.
- `memory.py`: `meta` (holds the pool's salt) and `pool` tables; `pseudonym()`, `add_to_pool()`, `pool()`, `leave_pool()`.
- `orchestrator.py`: every newly confirmed audit joins the pool, with its area and time if the shift logger was on, and its collective findings are marked `pooled`. `_logged_trips()` became `_track_before()` so the track is read once.
- `scripts/simulate.py`, `scripts/collective.py` (new). `data/simulated.db` is gitignored (36 MB, rebuilt in seconds).
- `tests/test_collective.py` (19 new). Two queue tests now expect `pooled` instead of `new`. Removed two unused imports (`advocate.py`, `orchestrator.py`) that were there before today. 555 → 574.

### Commands used
```bash
uv run python scripts/simulate.py      # 200 riders, ~171k orders, ~4 s
uv run python scripts/collective.py    # the evidence brief; --json out.json for the dashboard
uv run pytest -q                       # 574 passed
uvx ruff check --select F src scripts tests
```

### Concepts and decisions explained

**1. Why simulate, and why through the real Auditor**
Collective Insights only means something with many riders, and PayCheck has none yet. A dataset of made-up *findings* would only test the aggregation. Instead the simulator makes up *what happened* (the km ridden, the minutes waited) and *what the screen showed* (possibly underpaid), and the real Auditor decides what's wrong, exactly as for a worker's screenshot. So a 171k-order run also stress-tests the Auditor: every planted issue must come out as the right finding kind, nothing unplanted may appear, and the Auditor must never claim more than was really taken. It claims 53–100%: GPS km are trimmed 3%, small gaps fall inside the margins, and for Zepto it can only claim the gap to the stated ₹20 minimum, not the extra per-order pay the card doesn't spell out.

**2. Ground truth makes the analysis testable**
Each planted issue records where, since when, and how much. The tests compare what the Collective reports against that list. The detected set must equal the planted set, with the right areas and start weeks, and the 2% noise must not show up. Without ground truth, "the dashboard shows a pattern" proves nothing. With it, a false positive or a missed pattern fails a test. Seeding (`random.Random(seed)`) makes it reproducible: the same seed gives the same city, byte for byte.

**3. Anonymisation is a data design, not a filter at the end**
The pool record is built *without* the things that identify someone: no worker id (a salted hash, only for counting distinct riders), no order id, no coordinates (an area name), no clock time (day + time-of-day slot). The salt sits in the database and is random per install. Without it you can't hash every Indian mobile number and look one up. With it you can, so the hash is pseudonymous, not anonymous, and the real protection is in what gets *reported*: **k-anonymity**, nothing about a group of fewer than 5 riders. A pattern that only 3 riders share could point at who they are, and it's too thin to be evidence anyway. `leave_pool()` works because the hash can be recomputed from the worker id with the salt.

**4. Comparing the same riders before and after (composition effects)**
"Average ₹/hour fell 18% after the rate cut" can be wrong both ways if *who* is riding changed: new riders who are slower, or the best riders leaving for another app. So the rate-change comparison only uses riders with at least 5 orders in the 28 days before **and** 5 in the 28 days after. The test adds 10 well-paid newcomers who only rode after the cut and checks they don't change the answer. It's a simple form of a paired / panel comparison.

**5. Pooled rate, not an average of averages**
₹/hour for a group is all their net pay over all their time. Averaging each rider's ₹/hour would let a rider with two lucky orders count as much as one with 500. Same rule as the Coach.

**6. The right denominator**
"Km undercounted on 42% of orders" needs the right "of". Only GPS-logged orders *can* show km_undercounted, so its rate is out of GPS-logged orders. Dividing by every order would make it look 25% smaller, and smaller again in areas where fewer riders use the logger, which would fake a difference between areas.

**7. Concentration and onset, kept simple**
A pattern is an area where a finding is on ≥5% of checks and at least 2× the rate in the rest of the platform. If no single area stands out but it's common everywhere (Zepto), it's reported platform-wide. The start week is a simple change-point search: try every split of the weekly series (at least two weeks on each side) and keep the one with the biggest jump, if the rate after is at least 3× the rate before. It's easy to explain to a union rep ("since the week of 17 Aug"), and the tests pin it to the planted dates.

### Bugs / surprises and how they were fixed
- **Withheld groups were counted twice.** A finding in too few riders was hidden for its area *and* for the platform-wide fallback, so "2 left out" for one thing. The k-anonymity test caught it. Now it's counted once per platform and finding kind.
- **The simulator's bookkeeping got tangled.** My first version tracked "₹ taken" with a chain of `or`s that mixed amounts and flags. I rewrote it as before/after: compute the pay shown, apply the planted change, compute it again, and the difference is what was taken. Easier to read and obviously right.
- **Consuming the queue broke two old tests.** They expected the rate-cut finding to wait as `new` in the collective queue. Now the Collective takes it at once and marks it `pooled`, so the tests were updated to say that, and they now also check that the pool record has no worker id.
- **Fast enough without tricks.** I expected 171k Pydantic-validated audits to be slow. It takes about 4 seconds, so the tests run the full 200-rider city once per module instead of a smaller, less realistic one.

### Interview questions
<details><summary>Q: How do you test an analytics feature when there's no real data?</summary>
Generate data with known answers. Plant specific effects with a recorded ground truth (where, when, how big), run the real pipeline on it, and assert the output matches the truth exactly: everything planted is found, in the right place and time, nothing else is, and noise stays below the threshold. Seed the generator so failures reproduce. Then be honest that the numbers come from your model of the world, not from the world.
</details>

<details><summary>Q: What's k-anonymity, and is hashing the user id enough?</summary>
k-anonymity means any reported group contains at least k people, so no output points at fewer than k individuals. Hashing an id is pseudonymisation, not anonymisation: phone numbers are a small space, so an unsalted hash can be reversed by trying them all. A secret salt stops outsiders, but whoever holds the salt can still link records. So I minimise what's stored (area, day, slot; no ids, coordinates or times) and enforce k = 5 on everything reported.
</details>

<details><summary>Q: How would you measure the effect of a pay-rate change on earnings?</summary>
Compare the same workers before and after, in a fixed window around the change, using pooled pay over pooled time (net of fuel). Same workers removes composition effects (newcomers, leavers). The next steps would be a control group, such as riders on an unchanged platform in the same weeks, as a difference-in-differences, to separate the cut from seasonality (monsoon, festivals).
</details>

<details><summary>Q: Why is the rate of a finding computed over GPS-logged orders only?</summary>
The denominator has to be the orders where the finding was *possible*. km_undercounted can only be detected with a GPS log, so dividing by all orders understates it, and understates it more in areas where fewer riders use the logger. That creates fake differences between areas.
</details>

### Open items carried forward
- [ ] "Against X% in other areas" includes other affected areas (Koramangala's comparison includes HSR). Could exclude areas that are themselves flagged.
- [ ] Rate impact has no control group, so seasonality could look like a rate effect. Difference-in-differences against an unchanged platform is the next step.
- [ ] Workers aren't told that their audits join the anonymised pool, and there's no LEAVE command yet (the method exists). Belongs with the Day 21 privacy work.
- [ ] Nothing is shown to workers yet ("23 other riders in your area had this too"). The dashboard (Days 18–19) reads `scripts/collective.py --json`.
- [ ] The simulator's pay model is illustrative, like the rate cards, so its ₹/hour numbers aren't real findings.

---

## Days 18–19 — The dashboard: a rider's page, collective evidence, agents live (2026-10-06)

### What changed (files)
- `dashboard/` (new): Next.js 16 app, TypeScript, plain CSS modules, no UI kit. `src/app/me` (rider's page + `strings.ts` in 4 languages + the `Meter`), `src/app/collective` (page + `AreaMap.tsx`), `src/app/live` (demo chat + agent log), `src/lib/api.ts` (types mirroring the API), `src/lib/format.ts` (₹ in Indian format, dates per language).
- `src/paycheck/dashboard.py` (new): `/api/me` (page link → the rider's checks, complaints, clocks), `/api/collective` (cached per pool version), `/api/live` + `/api/live/stream` (server-sent events) and `/api/demo/*` (operator token).
- `src/paycheck/trace.py` (new): the in-memory step log for the live view.
- `orchestrator.py`: a `step()` at every decision; new **PAGE** intent; `clock_items()` and `latest_by_audit()` made public for the API; the local variable `step` renamed `rung` (it shadowed the new function).
- `memory.py`: `page_links` table; link code shared with the shift link (`_new_link`, `_link_worker`). `collective.py`: `AreaStat` / `areas()` for the map. `config.py` + `.env.example`: `DASHBOARD_URL`, `DASHBOARD_TOKEN`, `COLLECTIVE_DB`. `main.py`: the router and CORS. `i18n.py`: PAGE in HELP and two new lines, in Hindi, Bengali and Kannada.
- `tests/test_dashboard.py` (16). 574 → 590.

### Commands used
```bash
npx create-next-app@latest dashboard --ts --app --eslint --no-tailwind --src-dir --use-npm
npx tsc --noEmit && npx eslint src && npm run build      # in dashboard/
uv run pytest -q                                         # 590 passed
node scripts/validate_palette.js "<hexes>" --mode light  # the dataviz colour checker
uv run --with playwright python shots.py                 # drove every page in Chromium, desktop + phone
```

### Concepts and decisions explained

**1. The dashboard is only a view**
All logic stays in Python, behind the same Memory and Orchestrator the bot uses. The Next.js app fetches JSON and draws it. One source of truth, one test suite for the rules (pytest), and the dashboard can be replaced without touching anything that decides money. The worker page even reuses the Orchestrator's own deadline code (`clock_items()`), so the page and the chat can never disagree about a date.

**2. Three audiences, three kinds of access**
A rider's page is private: a bearer secret in the URL `#fragment` (browsers never send fragments to servers, so it stays out of logs and Referer headers), stored only as a SHA-256 hash, and a new link revokes the old one. It's a separate table from the shift link, because "give me my page" shouldn't silently turn off GPS logging. The collective view is public because it's built only from data that's already anonymised and k-thresholded, so there's nothing to protect. The live view shows message text, so it needs an operator token. Without `DASHBOARD_TOKEN` it's off, not open: fail closed.

**3. Streaming agent steps: server-sent events read with fetch**
The live view needs the server to push. SSE is plain HTTP, one direction, and reconnects easily, which is all this needs (WebSockets would be two-way, which isn't needed). The browser's `EventSource` can't send headers, so the token would have to go in the URL and land in logs. Reading the stream with `fetch` + a stream reader lets the token travel in `Authorization`. The server side is a generator that polls a thread-safe ring buffer. The bot runs in worker threads (the WhatsApp webhook), so a lock-guarded deque plus "give me steps after id N" is simpler and safer than passing events between threads and the event loop. A comment line every ~15 s keeps proxies from closing a quiet connection.

**4. Tracing without leaking**
Each message is a "run" (a `ContextVar`, so nested agent calls know which run they're in without passing it around). Steps carry no worker id: a 6-hex tag hashed with a random salt that changes on restart, so the tag can't be matched to a phone number. Steps outside a message (scripts, tests) are dropped. Only the last 500 are kept, in memory: it's a demo window, not an audit log.

**5. Colour that survives colour-blindness**
I ran the palette checker instead of trusting my eye. Two findings changed the design. My brand red and green are **indistinguishable for protanopes** (ΔE 2), so "pattern found" is a ▲ shape plus words, never red alone. My first 5-step green ramp had adjacent steps too close (ΔE 11.6), so it became 4 steps (ΔE ≥ 15). The light steps are under 3:1 contrast on paper, so every stop has a dark outline and the same numbers appear in text (tooltip, pattern list, table). In the live view each agent is a letter, and the dark vs yellow discs say "code decides" vs "a model writes", with the words beside them.

**6. A schematic, not a map**
Map tiles would mean a third-party server learning who looks at which area, an API key, and lots of visual noise. The areas are drawn at their real positions as a transit-style schematic: stop size = riders, fill = net ₹/hour, joined to their nearest neighbours. Labels are placed by a small greedy algorithm: biggest stops first, each label tries right, left, above and below, and takes the spot that overlaps the fewest stops and labels already placed. The first version with hand-picked sides collided in the dense Koramangala–BTM–Jayanagar cluster.

**7. Quantile bins and why they merged**
The map's colour bins are the quartiles of ₹/hour across areas. In the simulation every area earns ₹58–63, so rounding the edges to ₹5 made them all ₹60 ("₹60–₹60" in the legend). Now the edges are to the rupee and equal edges merge, so the legend never shows an empty or impossible bin. With real data the spread would be wider.

**8. One moving thing**
The amount owed rolls up once, like a fare meter, then stops. It's skipped for "reduce motion", and screen readers get the final figure at once (the animated number is `aria-hidden`). Everything else is still. On a worker's phone in the sun the page is light, high-contrast, and in their script (Anek, one type family with Latin, Devanagari, Bengali and Kannada).

### Bugs / surprises and how they were fixed
- **`scrollIntoView()` returns a Promise in new Chromium.** My one-line effect `useEffect(() => end.current?.scrollIntoView(...))` returned it, React treated it as a cleanup function, and the live page crashed with "destroy is not a function". Braces around the body fixed it. Lesson: never use an expression-bodied arrow for `useEffect`.
- **Next 16's lint rule against `setState` in an effect.** Reading the URL fragment or sessionStorage in `useEffect` and then setting state was flagged (it causes an extra render and a server/client mismatch). `useSyncExternalStore` is the right tool for reading browser-only values: a server snapshot (`undefined`/`null`) and a client one, with no mismatch.
- **Wrong test expectation, right code.** I expected Auditor → Explainer → Collective. The trace showed Auditor → Collective → Explainer, which is the real order in `_confirm`. The tracer caught my own wrong mental model.
- **Sharing one Orchestrator between WhatsApp and the dashboard** would have shared one SQLite connection across threads without a common lock. I reverted it: each part opens its own connection and SQLite handles the two, like the shift logger.
- **Doubled full stops** in trace lines ("not set.. Waiting"): the reason already ended with one.

### Interview questions
<details><summary>Q: How do you give someone access to a private page without accounts or passwords?</summary>
A capability URL: a long random token in the link, sent over a channel they already control (their WhatsApp). Put it in the `#fragment` so browsers never send it to the server or leak it in Referer headers. The page reads it and sends it as a Bearer header. Store only its hash, so a database leak doesn't open anyone's page. Let a new link revoke the old one. And give each capability its own token (page vs GPS logging), so revoking one doesn't break the other.
</details>

<details><summary>Q: SSE, WebSockets or polling for a live view?</summary>
Here the server pushes and the client never sends anything on the channel, so SSE fits: plain HTTP, works through proxies, simple reconnect. WebSockets add two-way framing nobody needs. Polling would work but adds latency or load. One catch: `EventSource` can't set headers, so to keep a token out of the URL I read the SSE stream with `fetch`. There's also a `/api/live?after=N` polling endpoint as a fallback and for tests.
</details>

<details><summary>Q: How did you make the charts accessible?</summary>
Colour is never the only channel. Patterns are a ▲ shape plus words. Before vs after are hollow vs filled dots. Agents are letters. The palette was checked with a script for colour-vision deficiency, not eyeballed, and that caught a red/green pair that's identical for protanopes. Every mark has a text equivalent (tooltip, list, visually hidden table header). The map's stops are keyboard-focusable buttons with labels, and motion respects `prefers-reduced-motion`.
</details>

<details><summary>Q: Why keep the business logic out of the frontend?</summary>
Money and legal deadlines must be computed in one place, tested once, and shown the same everywhere: the chat, the page, the brief. The page calls the same `clock_items()` the bot uses. The frontend formats and draws; it never decides who is owed what.
</details>

### Open items carried forward
- [ ] Map labels are small at phone width (the SVG scales down). The pattern list carries the same facts in readable text; a phone-specific label size would need the placement to account for it.
- [ ] The worker page is read-only. Approving a draft (SEND) still happens in the chat, on purpose, so there's one approval path.
- [ ] `/collective` loads the whole pool into memory once per change (0.8 s for 171k records). Fine now; a real deployment would aggregate in SQL or incrementally.
- [ ] The live view's steps are lost on restart (by design). If organisers want history, that's a separate, consented log.
- [ ] Deploy (Day 20): the dashboard and API on two origins, `DASHBOARD_URL` set for CORS and the PAGE link.

---

## Days 21–22 — Hardening, then docs (Oct 8, 2026)

Day 20 (the real-phone test) is still open: it needs the Meta app and an evening with the phone. Days 21 and 22 needed neither, so they went first.

### What changed (files)
- `src/paycheck/redact.py` (new): masks phone numbers, Aadhaar, PAN, card numbers, e-mail and UPI ids. `RedactingFilter` for log handlers, installed on root and uvicorn's loggers in `main.py`.
- `src/paycheck/limits.py` (new): a sliding-window `RateLimiter` and the per-worker `Limits` (messages a minute and a day, screenshots and voice notes a day, "tell them once").
- `src/paycheck/trace.py`: every step's text and data go through `redact()`.
- `src/paycheck/channel.py`: per-worker locks instead of one global lock; rate-limit check; `TooBig` and `MAX_MEDIA`; typed text cut to 2,000 characters; three new worker-facing lines.
- `src/paycheck/memory.py`: every public method holds an `RLock`; SQLite `timeout=15` and WAL mode.
- `src/paycheck/whatsapp.py`: refuses a file Meta says is too big before downloading it; skips one malformed message instead of failing the webhook.
- `src/paycheck/main.py`: `/api` rate limits per address, a lock-out after 10 wrong tokens a minute, 400 for a body that isn't JSON.
- `src/paycheck/config.py`, `llm.py`: `LLM_TIMEOUT` (120 s) and `LLM_MAX_RETRIES` (3), instead of hard-coded 300 s × 6.
- `src/paycheck/i18n.py`: "too big", "slow down", "come back tomorrow" in Hindi, Bengali and Kannada.
- `dashboard/src/app/me/`: errors in the worker's language (remembered from the last load) and a Try again button.
- `tests/test_hardening.py` (32), `tests/conftest.py` (fresh limiters per test). 590 → 625 tests.
- Docs (Day 22): `README.md` (portfolio intro, Mermaid architecture diagram, "Privacy, safety and limits"), `docs/SETUP.md` (new), `docs/THIRD_PARTY.md` (new), `.env.example`, MIT license fields in `pyproject.toml` and `dashboard/package.json`, `.gitignore` for the WAL files.

### Commands used
```bash
uv run pytest -q                                                     # 625 passed
uv run uvicorn paycheck.main:app --port 8765                          # smoke test: 10 × 401, then 429
uv run --with pip-licenses pip-licenses --packages <runtime deps>     # Python licenses
npx license-checker-rseidelsohn --production --summary                # npm licenses (in dashboard/)
uv run --with playwright python shot.py                               # /me error state in Hindi; Mermaid render check
```

### Concepts and decisions explained

**1. Where personal data actually leaks**
Before writing a redactor I traced where a worker's free text goes. The models never get it: the Explainer and Advocate get audit numbers, and the vision model gets the image. It goes to two places: the live view (an operator watches every message) and the logs (a traceback can quote input). So redaction sits at those two exits, not on everything. Masking text before the Orchestrator would have broken order-number matching for nothing.

**2. Over-mask, never under-mask**
A redactor makes two kinds of mistake. Masking an order number in a log costs nothing. Missing an Aadhaar number is a leak. So the last pattern masks any run of 10+ digits, whatever it is. What it must never touch are amounts, dates and times, because the live view is useless without them. That's a test of its own (`₹1,250.50`, `2026-10-08 12:30`, `हाँ, सही है ₹40` come back unchanged).

**3. Logging filters: handler, not logger**
A filter on a *logger* only sees records logged on that exact logger, not ones propagated from children. A filter on a *handler* sees everything that handler writes. Tracebacks are formatted lazily by the formatter, so the filter formats and masks them itself (`exc_text`) and clears `exc_info`. The smoke test caught one more thing: uvicorn's access formatter unpacks `record.args` as a tuple, so arguments are masked one by one rather than merged into the message.

**4. Sliding window, in memory, on purpose**
A sliding window (a deque of timestamps per key) is exact and simple; a token bucket would allow bursts, which isn't wanted here. In memory is right for one process: a restart only forgets counts. Several processes would need Redis. That's written down as a known limit, not hidden. Memory stays bounded: keys with nothing in the window are dropped once there are 100k of them.

**5. What to limit is about cost, not just abuse**
Screenshots get their own daily cap (60) because each is two vision calls against a free-tier quota, and voice notes another (100). Typing stays allowed when screenshots run out. A flooding phone is told once in 10 minutes ("please wait a minute", in their language), then ignored: replying to every message would itself cost WhatsApp sends.

**6. One slow worker shouldn't stall everyone: per-worker locks**
Before, one global lock meant a 30-second screenshot read for rider A made rider B wait, and with 300 s × 6 retries the worst case was 30 minutes for everyone. Now:
- **Per-worker lock**: one rider's messages stay in order (a YES never overtakes the screenshot it confirms).
- **Memory has its own re-entrant lock** around every public method, so threads share one SQLite connection one statement sequence at a time. Re-entrant because methods call each other (`pseudonym()` inside `leave_pool()`).
- **WAL mode**: the shift logger's and dashboard's connections read while the bot writes, and `timeout=15` waits for a write lock instead of failing with "database is locked".
The test proves it: rider A's read is held open on an `Event`, and rider B gets an answer in under 2 s.

**7. Webhooks: never return 500 for bad input**
Meta resends anything that doesn't get a 2xx, for days. One malformed message used to raise a `KeyError` → 500 → endless retries, and the good messages in the same call were lost too. Now each message is parsed on its own, the bad one is logged and skipped, and the call returns 200. A body that isn't JSON is a 400 (the sender's fault, so no retry).

**8. Refuse big files before downloading them**
Meta's media lookup returns `file_size` before the download. Checking it first means a 50 MB video is never fetched into memory. The byte count is checked again after the download, because not every channel says the size up front.

**9. Rate limits behind a tunnel**
Behind cloudflared every request comes from 127.0.0.1, so a per-address limit would be one bucket for everyone. uvicorn rewrites `request.client` from `X-Forwarded-For`, but only for proxies in `--forwarded-allow-ips` (default 127.0.0.1, which is right for a local tunnel). Trusting that header from anywhere would let any client pick its own address and dodge the limit, so SETUP.md says not to.

**10. The license check (Day 22)**
Everything is permissive except three things worth knowing. certifi is MPL-2.0: copyleft per file, so it only matters if you modify certifi. sharp-libvips is LGPL: dynamically loaded, optional, not shipped in the repo. caniuse-lite is CC-BY data that needs attribution. "UNLICENSED" in the npm report was our own `package.json` with no license field, which is now fixed.

### Bugs / surprises and how they were fixed
- **uvicorn's access log broke under the filter** (`Message: '127.0.0.1 - "GET /health..."'`, a logging error printed instead of the line). I had replaced `record.args` with `None`, and uvicorn's formatter reads `args` as a 5-tuple. The fix masks each argument in place, and a regression test builds an access-log record.
- **Tests sharing global limiters**: 600 tests from one "testclient" address in a few seconds would trip 120/minute. `tests/conftest.py` gives every test fresh limiters, which is also the honest model: each test is "a new minute".
- **The `/me` error was in English** even for a Hindi rider, because the language comes from the response that just failed. The page now remembers the last language in `localStorage` (a convenience: storage blocked → English).

### Interview questions
<details><summary>Q: How did you handle PII in logs?</summary>
I first mapped where personal text actually goes. Here that's the operator's live view and the server logs, not the models. Redaction sits at those exits: a function applied to every trace step, and a `logging.Filter` on the handlers (not the loggers, so propagated records are caught too). The filter also masks tracebacks, since exceptions can quote input. The patterns are biased to over-mask, any 10+ digit run included, with tests that amounts and dates are never touched.
</details>

<details><summary>Q: Sliding window vs token bucket vs fixed window?</summary>
A fixed window allows 2× the limit across a boundary. A token bucket allows bursts up to the bucket size, which is good for APIs with bursty clients. A sliding log (timestamps in a deque) is exact and costs O(limit) memory per key, which is fine for limits of 20–300. I wanted no bursts on a costly vision model, so a sliding log. For many processes, it would be a Redis sorted set or a GCRA.
</details>

<details><summary>Q: You share one SQLite connection between threads. Isn't that unsafe?</summary>
Python's sqlite3 refuses cross-thread use by default for a reason: two threads interleaving statements on one connection can commit each other's half-done transactions. I allowed it (`check_same_thread=False`), but every Memory method holds an RLock, so each method (and the transaction inside it) runs alone. Ordering across a worker's several calls comes from a per-worker lock in the channel layer. Other processes' connections are handled by SQLite's file locking, with WAL so readers don't block the writer and a busy timeout instead of an immediate "database is locked".
</details>

<details><summary>Q: Why does your webhook return 200 for a message it couldn't parse?</summary>
Because the status code tells the sender whether to retry. Meta retries non-2xx for days, so a 500 for one bad message means it comes back forever and blocks the good messages delivered with it. Bad *transport* (not JSON, bad signature) is a 4xx. A *message* we don't understand is logged and acknowledged.
</details>

<details><summary>Q: How do you rate-limit per IP behind a proxy safely?</summary>
Use the forwarded address only when the immediate peer is a proxy you trust (uvicorn's `--forwarded-allow-ips`). Otherwise `X-Forwarded-For` is just a header the client controls, and every request can claim a new IP. Behind a local tunnel the trusted peer is 127.0.0.1. Behind a cloud load balancer it's the balancer's range.
</details>

### Open items carried forward
- [ ] Day 20 (real phone, WhatsApp, shift logger, deploy) still needs the Meta app and a phone session.
- [ ] Rate-limit counts reset on restart and assume one process (fine for one VM; Redis for more).
- [ ] The new Hindi/Bengali/Kannada lines need the same native-speaker check as Day 9's.
- [ ] Redaction patterns are India-specific (+91 mobiles, Aadhaar, PAN). Another country needs its own.

---

## Day 23 — The demo script (Oct 8, 2026)

The video needs a story that plays the same way every take, and dates that make sense on screen. The recording itself is left to me: it needs a voice and a screen recorder.

### What changed (files)
- `docs/DEMO.md` (new): the 3-minute shot list with narration (about 420 words), the setup checklist, a variant for when the real-phone test (Day 20) is done, a voice cutaway, and answers to likely questions.
- `src/paycheck/demo.py` (new): the story as data (12 beats: day, caption, what the rider sends), a `Clock` the demo moves forward, and `demo_bot()`, the real Orchestrator reading mock screens perfectly, with `offline` swapping the two writing models for their templates.
- `scripts/demo.py` (new): plays it. Enter between beats (the person recording sets the pace), `--auto`, `--offline`, `--voice` (Mac voice → Whisper → spoken reply), `--db` to keep the rider for the `/me` page.
- `src/paycheck/config.py`: `DEMO_TODAY` and `config.today()`. The Orchestrator's default clock is now `config.today`, so one setting pins the chat, the server and the dashboard together.
- `src/paycheck/evidence.py`: `mock_result()` moved here from `dashboard.py`. The dashboard, `scripts/chat.py` and the demo all used their own copy of "a mock screen's ground truth as an EvidenceResult"; now there's one.
- `tests/test_demo.py` (4). 625 → 629 tests. README, SETUP (env table), `.env.example`, ROADMAP.

### Commands used
```bash
printf 'hindi\n/truth swiggy_weekly_missing_bonus\nहाँ\n...' | uv run python scripts/chat.py --fresh --mute   # first dry run
uv run python scripts/demo.py --auto --offline        # the whole story, no model
uv run python scripts/demo.py --auto --offline --db <scratch>/demo.db   # then /api/me through TestClient, DEMO_TODAY pinned
uv run pytest -q                                      # 629 passed
```

### Concepts and decisions explained

**1. A dry run first, and it found the real problem**
Before writing anything I piped the story into the terminal chat. Every agent worked, but the screen said the IDRC deadline was "10 days ago": the mock payout is dated 14–20 Sep and today is 8 Oct. Viewers would see a rider who missed the deadline. Nothing was broken. The clock was the problem, so the fix was the clock, not the mock data.

**2. Inject the clock, don't fake the data**
The Orchestrator already took `today` as a parameter (added on Day 8 for deadline tests). The demo passes a `Clock` object it moves forward: Monday for the first complaint, Wednesday for "two days later, escalate". Changing the mock dates instead would have broken the 600+ tests that pin those dates, and dates would drift again next month. For the dashboard, which runs in another process, `DEMO_TODAY` in `.env` does the same job. It is one function (`config.today()`) that every default clock goes through, so the chat and the page can't disagree. Hours, ₹/hour and GPS times still use the real clock; only "which deadlines have passed" needs pinning.

**3. The story is data, tested like code**
The 12 beats are a list in `src/paycheck/demo.py`, not text in a doc. The test plays them through the real agents and checks what the narration claims: ₹600 found, no deadline passed, the IDRC complaint cites Section 22 and mentions the in-app ticket, the Action Taken Report is due 13 Oct, and the Blinkit cut goes to the Collective with no appeal offered. If a later change breaks a beat, a test fails, instead of the problem showing up in the middle of a recording.

**4. Record offline**
With a model on, the report wording changes from take to take, and the free tier sometimes stalls for 30 seconds. The templates the agents fall back to say the same thing, checked, every time. The video shows the system honestly (the narration says the model normally writes these), and a re-take doesn't change the words under the voiceover.

**5. Narration comes from the pitch, not the feature list**
Three points, repeated: code does the math, the rider approves every step in their language, and a missing bonus (appeal) is a different problem from a rate cut (collective). Features that don't serve those three (Coach, shift logger, rate-card screenshots) are left out of the 3 minutes. They're in the README for anyone who looks.

### Bugs / surprises and how they were fixed
- **"Deadline passed 10 days ago"** on the first dry run: fixed with the pinned clock (above).
- **Three copies of `mock_result`** (dashboard, chat script, and the one I was about to write). Moved to `evidence.py` before adding a fourth.
- **The live model's report said "₹600.00" and ended with "कोई अतिरिक्त सूचना नहीं है" ("no additional information")**: harmless, the amount checks passed, but it reads oddly on camera. One more reason to record with the templates.

### Interview questions
<details><summary>Q: How do you test code that depends on the current date?</summary>
Make "today" a dependency: a callable passed in, defaulting to the real clock. Tests pass a fixed date, and the demo passes a clock it moves forward. For a separate process, one config value feeds the same default. The thing to avoid is calling `date.today()` deep inside the logic. Then the only option is patching globals or a library like freezegun, which works but hides the dependency.
</details>

<details><summary>Q: How did you make the demo reproducible?</summary>
Three sources of variation, each removed on purpose: the vision read (mock ground truth instead of a live read, since the read is measured separately in the model comparison), the text model's wording (templates, offline), and the date (pinned clock). What's left is the real Orchestrator, Auditor, Advocate and memory. The story itself is a tested list of beats, so the demo can't drift from the code.
</details>

<details><summary>Q: Isn't a mocked demo dishonest?</summary>
It would be if it hid what was mocked. The video says on screen that the screenshots are mocks, the city is simulated and the dates are pinned, and the README has the live model comparison with real accuracy numbers. The mocks remove variation that isn't the point (one model's wording on one day), not the logic being shown.
</details>

### Open items carried forward
- [ ] Record the video (docs/DEMO.md): the narration and screen recording are mine to do.
- [ ] Day 20 (real phone) still open. If it's done first, the WhatsApp take replaces the terminal one.
- [ ] Day 24: portfolio write-up with screenshots, final review.

---

## Day 24 — Portfolio write-up and final review (Oct 8, 2026)

The last day turns the README from a reference manual into something a reader gets in two minutes: the story, the pictures, the decisions worth asking about, and what isn't done.

### What changed (files)
- `README.md`: new sections at the top. "The story" (Sunil's week, the same story as the demo), a row of three screenshots, "What's worth a look" (eight decisions, each linked to the section that explains it) and "What isn't done".
- `docs/screenshots/` (new): `me-phone.png` (the rider's page in Hindi, at phone size), `collective-top.png`, `live.png`. About 1 MB together.
- `ROADMAP.md`: Day 24 ticked.

### Commands used
```bash
mv data/paycheck.db <scratch>/                                   # my own test data, out of the way
uv run python scripts/demo.py --auto --offline --db data/paycheck.db   # seed the demo rider, keep the /me link
COLLECTIVE_DB=data/simulated.db DASHBOARD_TOKEN=… DEMO_TODAY=2026-09-23 uv run uvicorn paycheck.main:app --port 8000
cd dashboard && npx tsc --noEmit && npm run lint && npm run build && npx next start
uv run --with playwright python shots.py docs/screenshots "<me link>"   # three screenshots
mv <scratch>/paycheck.db data/                                   # put it back
git grep -E "nvapi-|sk-…|gsk_…|AIza…"                            # no keys in tracked files
uv run pytest -q                                                 # 629 passed
```

### Concepts and decisions explained

**1. A README is read in this order: what it is, does it work, why should I care, how**
Recruiters and interviewers skim. So the top now answers "what is this" (one line), "show me" (story + screenshots), and "what's clever here" (decisions with links), before any agent's internals. The detailed sections stayed as they were. They're the evidence the links point to.

**2. Name the decisions, not the features**
"Has 7 agents" says nothing. "The confirm word is matched by keyword, never by a model, because a misread YES can't be undone" gives an interviewer something to ask about. Each bullet in "What's worth a look" is a trade-off I can defend for five minutes.

**3. Saying what isn't done is a strength**
No real riders, illustrative rate cards, no phone test, translations not checked by native speakers, single process. Saying so up front makes the rest believable. A reviewer who found these alone would wonder what else was hidden.

**4. Screenshots from the production build, with honest data**
The dev server draws a Next.js badge in the corner, and it covered text on the phone-size page. A production build (`next build && next start`) has none, and building it doubled as the final build check. The screenshots use the demo rider and the pinned date, so the deadlines in them make sense. The collective page's own "Simulated city" banner is visible in its screenshot.

**5. Don't trample local state to take a picture**
The server's database path is fixed (`data/paycheck.db`), so seeding a demo rider there would have mixed with my own test data. I moved the file aside, seeded, took the shots, then deleted the demo database and moved mine back. One small habit: before overwriting anything, make it reversible.

**6. A final review is a checklist, not a feeling**
- Tests and the dashboard's type check, lint and build all pass.
- No `.env`, database, key-shaped string or phone number in any tracked file.
- Every relative link and `#anchor` in the docs resolves (a 20-line script that turns headings into GitHub-style anchors).
- No stale claims: test counts match, and there are no hackathon mentions outside the history.

### Bugs / surprises and how they were fixed
- **The dev-mode badge covered a line of Hindi** in the first `/me` screenshot. Fixed by using the production build.
- **The live view said "you already sent this one"**: the first take had already stored that payout for the demo rider, and duplicate payouts are counted once, as designed. The retake used a different mock screen after a server restart.

### Interview questions
<details><summary>Q: Walk me through this project in two minutes.</summary>
Delivery riders in India can't check their pay: it's a screen of line items against rules they never see, often in a language they don't read. PayCheck is a WhatsApp assistant. A vision model reads the payout screenshot, the rider confirms it, and deterministic Python audits it against the platform's own rate card. If they were underpaid, PayCheck drafts a complaint that the rider approves, then tracks it up Karnataka's legal escalation ladder. If the rules themselves got worse, which no one can appeal alone, the finding goes into an anonymised pool where patterns across riders show up. The models only read and write, and code checks everything they say. There are 629 tests, and it runs on a free or local model.
</details>

<details><summary>Q: What would you do next?</summary>
Get real data: blurred payout screens and app rate cards from a handful of riders, and a native speaker to check the translations. Then the real-phone WhatsApp test and a small deploy. Scaling comes after that. The single process would need Redis for rate limits and Postgres instead of SQLite, but there's no point before real users.
</details>

<details><summary>Q: What are you least happy with?</summary>
The rate cards are illustrative, so the Auditor's "you were underpaid" depends on rules I wrote down rather than read from a platform. The design handles it (a rider's own rate-card screenshot overrides the built-in one, and the researcher's rates need a person's approval), but until real cards are in, the demo shows the machinery, not a real finding.
</details>

### Open items carried forward
- [ ] Record the demo video (docs/DEMO.md).
- [ ] Day 20: real-phone WhatsApp test and deploy (needs the Meta test number).
- [ ] Native-speaker check of the Hindi, Bengali and Kannada lines.
- [ ] The GitHub repo is private; make it public when it's ready to share.

---

<!-- Template for the next days:

## Day N — <title> (<date>)
### What changed (files)
### Commands used
### Concepts and decisions explained
### Bugs / surprises and how they were fixed
### Interview questions
### Open items carried forward
-->
