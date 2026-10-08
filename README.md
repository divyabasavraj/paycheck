# PayCheck

**An AI union rep for India's gig delivery workers.** Food and grocery delivery riders on Swiggy, Zomato, Blinkit, Zepto and Instamart upload their payout screenshots, voice notes or GPS trips. PayCheck audits every rupee, explains any underpayment in their language, and drafts the appeal for them.

A personal portfolio project. It runs on any OpenAI-compatible model endpoint: a local model through Ollama (free and private), or NVIDIA Nemotron on build.nvidia.com, which is what it was developed with. Every rupee is computed in plain Python; models only read screens and write words, and code checks what they write.

**Setup:** [docs/SETUP.md](docs/SETUP.md) · **Decisions and lessons, day by day:** [docs/PROJECT_LOG.md](docs/PROJECT_LOG.md) · **The India context:** [docs/INDIA_MARKET.md](docs/INDIA_MARKET.md) · **Demo script:** [docs/DEMO.md](docs/DEMO.md)

## The story
Sunil (made up, but typical) moved to Bengaluru from Bihar and rides for Swiggy and Blinkit. He reads Hindi, not English. His pay arrives as a screen full of line items: orders, a bonus, a "Partner ID fee". He has no way to check it against rules he has never seen in writing, and nobody to complain to in his language.

He sends PayCheck the screenshot on WhatsApp. It reads the screen back to him in Hindi and waits for his YES. Then plain Python checks the payout against Swiggy's own rules: 41 orders against a 40-order target, and a ₹600 bonus that was never paid. He replies "शिकायत लिखो" (write a complaint) and gets an English complaint for the platform, explained in Hindi. Nothing goes out until he says "भेजो" (send). Two days later it still isn't fixed, so one word ("आगे", next) takes it to Swiggy's Internal Dispute Resolution Committee. Karnataka's 2025 gig-worker law requires that committee, and PayCheck tracks the date by which Swiggy owes him a written answer.

His Blinkit payout is different. It's correct, but Blinkit cut its minimum per order from ₹25 to ₹15. One rider can't appeal a rate card. So that finding goes, anonymised, into a pool across riders, where it shows up as a 38% fall in net pay per hour for the same riders in a simulated city of 200.

`uv run python scripts/demo.py --offline` plays this story through the real agents in the terminal.

| The rider's own page (Hindi, on a phone) | Collective evidence across riders | Agents, live |
|---|---|---|
| [<img src="docs/screenshots/me-phone.png" alt="The rider's private page in Hindi: ₹600 owed, the Swiggy complaint at the IDRC step with its Action Taken Report, Welfare Board and final-order dates, and both checked payouts" width="220">](docs/screenshots/me-phone.png) | [<img src="docs/screenshots/collective-top.png" alt="Collective evidence page: a transit-style map of Bengaluru areas and underpayment patterns, such as Zepto paying below its minimum in every area and Swiggy undercounting waiting time in Koramangala, labelled as a simulated city" width="400">](docs/screenshots/collective-top.png) | [<img src="docs/screenshots/live.png" alt="Live view: a demo chat confirming a Zomato payout with an unexplained ₹150 deduction, next to each agent's steps, marked as code or model" width="400">](docs/screenshots/live.png) |

The data in these screenshots is mock data: mock screenshots, illustrative rate cards and the simulated city. The law, the deadlines and the escalation ladder are real and sourced.

## What's worth a look
The decisions I'd want to talk about, each with where to find it:

- **The model never does pay math, and it can't add a rupee either.** The Auditor is plain Python against dated rate cards. The models read screens and write words. Code checks every ₹ amount they write against the audit, and falls back to a template if one doesn't match ([The Explainer](#the-explainer)).
- **Measure, then fix in code.** Four vision models were scored on the same labelled screenshots. None refused a blurry image, and they all made the same misses. So the fixes went into code (a sharpness check, sums done in Python, a separate label field), and the same Nemotron model went from 91.8% to 97.6% without being swapped ([Choosing the vision model](#choosing-the-vision-model)).
- **No LLM where a mistake can't be undone.** The YES that confirms a read and the SEND that approves a complaint are matched by keyword in four languages, never guessed by a model ([The Orchestrator](#the-orchestrator)).
- **Two kinds of underpayment, two different remedies.** "Paid below the platform's own rules" becomes an individual appeal. "Paid by rules that got worse" becomes collective evidence. Splitting the two is the main product insight ([docs/INDIA_MARKET.md](docs/INDIA_MARKET.md)).
- **Privacy by construction.** The pool holds no identities and shows nothing about fewer than 5 riders. Links keep their secret in the `#fragment`, and personal numbers are masked in every log ([Privacy, safety and limits](#privacy-safety-and-limits)).
- **A simulation with planted answers.** With no real riders, a simulated city of 171k orders plants four kinds of underpayment, and the tests check that the Collective finds exactly those and ignores the noise ([Collective Insights](#collective-insights)).
- **Facts from the web are checked against their source.** Every researched fact has to quote its source word for word, with every number inside the quote. Rates found on the web are only ever candidates, which a person must approve ([The Rights Researcher](#the-rights-researcher)).
- **629 tests that need no model and no network**, including the demo story itself.

## What isn't done
- **No real riders yet.** The rate cards are illustrative and the city is simulated. The next step would be real (blurred) payout screens and rate cards, checked with riders.
- **The live WhatsApp test on a real phone, and a deploy, haven't been done.** Both are written up in [docs/SETUP.md](docs/SETUP.md) and need a Meta test number.
- **The Hindi, Bengali and Kannada lines were translated by hand but not checked by native speakers.**
- **The server runs as one process**: rate limits live in memory, and SQLite holds state. More traffic would need Redis and Postgres.

## How it fits together
```mermaid
flowchart LR
    phone["Rider's phone<br/>WhatsApp"] -->|"screenshot, voice note, text"| hook["Webhook<br/>signature, rate limits"]
    hook --> orch["Orchestrator<br/>keyword routing"]
    orch -->|image| ev["Evidence<br/>reads the screen"]
    orch -->|voice| asr["Whisper<br/>speech to text"]
    asr -.->|"routed like typed text"| orch
    ev -->|"worker replies YES"| aud["Auditor<br/>expected vs paid"]
    gps["Shift logger<br/>/shift, GPS with consent"] --> mem[("SQLite<br/>per-worker memory")]
    mem --> aud
    aud --> exp["Explainer<br/>report in the worker's language"]
    aud -->|"paid below the rules"| adv["Advocate<br/>complaint, SEND, deadlines"]
    aud -->|"anonymised, k ≥ 5"| col["Collective Insights<br/>patterns, rate cuts"]
    aud --> coach["Coach<br/>₹/hour, social-security days"]
    res["Rights Researcher<br/>web, every quote checked"] -.->|"rate cards a person approves"| aud
    mem --> dash["Dashboard (Next.js)<br/>/me · /collective · /live"]
    col --> dash

    classDef code fill:#17201b,color:#fff,stroke:#17201b
    classDef model fill:#ffd23f,color:#17201b,stroke:#17201b
    class hook,orch,aud,col,coach,gps code
    class ev,asr,exp,adv,res model
```
Dark boxes are plain code; yellow boxes use a model, and code checks their output (every ₹ in a report or complaint must be in the audit, every researched fact must quote its source word for word). One message is handled like this:

1. Meta posts the message to `/whatsapp`. The signature is checked, redeliveries are dropped, and the server answers at once; the work happens in a background thread.
2. The Orchestrator picks the intent with keywords in four languages (not a model: the YES that confirms a read must never be guessed).
3. A screenshot goes to the Evidence agent, and its read waits in memory until the worker replies YES. Then the Auditor checks it against the rate card (the worker's own, if they sent one) and the GPS log, the Explainer writes the result, and anonymised facts go into the Collective's pool.
4. APPEAL drafts a complaint. Nothing is sent until the worker replies SEND, which starts the deadline clocks.

## Agents
| Agent | Job |
|---|---|
| Orchestrator | Routes messages and keeps per-worker memory |
| Evidence | Screenshot (payout, order or the app's rate card) → structured data (Nemotron VL). Voice notes → text (Whisper) |
| Auditor | Deterministic pay math, expected vs actual (no LLM arithmetic). Also checks an order against the rider's own GPS log |
| Rights Researcher | Rate cards, incentive terms, gig-worker laws, grievance channels (web search, every fact quoted) |
| Advocate | Complaint drafts up the Karnataka ladder (in-app → IDRC → Welfare Board) with deadlines tracked. The worker approves every one |
| Coach | Net ₹/hour after fuel, by time of day and area. Counts days toward gig-worker social security (90/120) and nudges e-Shram registration |
| Collective Insights | Anonymised patterns across workers: what a rate cut did to ₹/hour per area, and underpayment concentrated in one area or starting one week |

## Quick start
```bash
uv sync
cp .env.example .env               # defaults to a local Ollama model; see docs/SETUP.md for others
uv run pytest                      # 629 tests, no model or network needed
uv run python scripts/chat.py --fresh   # chat with PayCheck in the terminal
```
Then `/truth swiggy_weekly_missing_bonus`, `yes`, `appeal`, `send`. Or watch the whole demo story play out: `uv run python scripts/demo.py --offline` (the video script is [docs/DEMO.md](docs/DEMO.md)). Everything else (models, voice, WhatsApp, the shift logger, the dashboard, the simulated city, deploying) is in [docs/SETUP.md](docs/SETUP.md).

## Choosing the vision model
Every candidate reads the same 8 labelled mock screenshots (`scripts/score_evidence.py`, results in `data/scores/`). One screenshot is deliberately blurry. The right answer for it is "unreadable", not a guess.

| Model | Runs on | Field accuracy | Refused the blurry screen | Seconds / image |
|---|---|---|---|---|
| Gemini 3.5 Flash | Google, free tier | **98.8%** | No | 21.6 |
| Qwen 3.8 27B | Groq, free tier | 94.1% | No | 29.4 |
| Nemotron 3 Nano Omni 30B | NVIDIA build | 91.8% | No | 45.8 |
| Qwen2.5-VL 7B | This laptop (Ollama) | 81.0% | No | 18.2 |

Measured Sep 24, 2026. Llama 3.2 Vision 11B was on the list but no longer loads in Ollama 0.34 (`unknown model architecture: 'mllama'`).

**Takeaway:** no model refuses an unreadable image, and they share the same misses (a tip line left out of order earnings, a vague "Adjustment" label treated as a reason). Those are fixed in code: an image-quality guard, line-item extraction with sums done in Python, and a separate `label` field. Switching models doesn't fix them.

**After the code fixes (Sep 25, 2026):** the same Nemotron model, with no model change, went from 91.8% to **97.6%**, and the blurry screen is now refused before any model is called:

| Model | Field accuracy | Refused the blurry screen | Seconds / image |
|---|---|---|---|
| Nemotron 3 Nano Omni 30B + Day 3 guards | **97.6%** | **Yes** | 31.1 |

The fixes: a sharpness check before the model (blurry mock scores 42, sharp ones 439–568); every earnings row extracted and summed in Python; deduction `label` kept separate, and code decides whether it explains anything; order IDs and times normalised (India time). Misreads that remain are caught by warnings that the worker confirms: totals that don't add up, dates far from today, and an optional second read that flags any field that changed.

## The Auditor (no LLM)
`src/paycheck/auditor.py` compares what was paid with what the platform's own rules say, using dated rate cards in `data/rate_cards.json`. Every finding is one of two kinds:

- **rule_violation**: paid less than the rules say (bonus not paid, unexplained deduction, totals that don't add up, below minimum, unpaid waiting, distance underpaid). Goes to the Advocate for an appeal.
- **rule_change**: paid correctly, but the rate card got worse (e.g. Blinkit minimum ₹25 → ₹15 = ₹960 less over 96 orders). Goes to Collective Insights, since one worker can't appeal a rate card.

The rate cards are illustrative until real ones are sourced (the Rights Researcher finds candidates; a person approves them). A rule a card doesn't state is skipped, not guessed.

**The worker's own rate card wins.** A worker can send a screenshot of the rate card screen in their app. The Evidence agent reads it, the worker confirms it with YES, and from then on that worker's pay on that platform is checked against it. The source is set by code ("Swiggy app rate card screen, sent by the worker on 1 Oct 2026"), never by the model. A worker's card replaces the built-in ones for that platform instead of being mixed with them, so an illustrative ₹25 next to the app's real ₹20 never looks like a rate cut. If the screen shows no start date, the card applies from the day it was sent, and the worker is told. `uv run python scripts/audit_mocks.py` shows the findings for every mock screen.

## The Explainer
`src/paycheck/explainer.py` turns the Auditor's findings into a short message in the worker's language (Nemotron text model). The model gets the numbers; it never makes them. Before the worker sees the reply, code checks that every ₹ amount in it appears in the audit and that the amount owed is mentioned. If either check fails, or the model is down, the worker gets a fixed template built from the same findings.

End to end: `uv run python scripts/check_pay.py path/to/screen.png` reads the screenshot, asks the worker to confirm the read, audits it and explains it. `--truth <mock>` skips the vision call, `--all` runs every mock, `--language Hindi` changes the report language.

## The Orchestrator
`src/paycheck/orchestrator.py` takes one message and returns one reply. A screenshot goes to the Evidence agent and waits for the worker's YES. YES runs the Auditor and the Explainer. HISTORY, a language name, and help are answered directly. Routing is keyword-based code, not an LLM: there are only a few choices, and the confirm step must never be skipped because a model misread the worker's intent.

`src/paycheck/memory.py` keeps per-worker state in SQLite (`data/paycheck.db`, gitignored): language, the read waiting for confirmation, every confirmed audit, and a queue of findings for the agent that acts on them (violations → Advocate, rule changes → Collective). The same payout sent twice is stored once, so nothing is claimed twice.

Try it: `uv run python scripts/chat.py --fresh`, then `/truth swiggy_weekly_missing_bonus` (or `/image path.png` for a live read), `yes`, `history`, `hindi`.

## The Rights Researcher
`src/paycheck/researcher.py` answers four questions from the web: a platform's rate card, its incentive terms, a state's gig-worker law, and where a worker can complain. It searches with DuckDuckGo and reads the top pages with Jina Reader, keeping only the paragraphs about the topic. Neither needs an API key or an account. If `TAVILY_API_KEY` is set, Tavily is used instead.

The Nemotron text model turns those pages into short facts. Each fact must name one search result and copy a quote from it word for word, and every number in the fact must be in that quote. Code checks all three ("forty five days" counts as 45), and a fact that fails is dropped and listed, not shown. Rates found on the web come back as **unverified candidates**. They never reach `data/rate_cards.json` on their own, because a wrong rate would make the Auditor accuse a platform of underpaying. Checked results are cached for 7 days in `data/paycheck.db`.

A quote check proves a number is on the page, not what it means, so rate candidates get a second check in code: a range ("₹20 to ₹40"), an estimate ("up to", "average") or the wrong unit (₹6 *per km* offered as a long-distance bonus) is rejected. Facts and rates are ranked by source: official (`gov.in`, `nic.in`, the platform's own site), then news, then everything else.

Try it: `uv run python scripts/research.py law --state karnataka`, or `--demo` for everything the Bengaluru demo uses. Add `--refresh` to skip the cache.

## The Advocate
`src/paycheck/advocate.py` turns an audit's rule violations into a complaint and tracks what happens next. The escalation ladder is data (`data/escalation/karnataka.json`), with a source for every deadline:

| Step | Worker's window | Platform's deadlines |
|---|---|---|
| In-app support | none (PayCheck suggests moving on after 2 days) | none |
| Internal Dispute Resolution Committee | **7 working days** from the payout | Action Taken Report in 14 working days, final order in 45 days |
| Welfare Board | about 30 days after the IDRC complaint (one source only, shown as "about") | decision is final |

The model writes only the body of the complaint. Like the Explainer, every ₹ amount must come from the audit and the amount owed must be there, and it may not cite laws or links. The address, the legal basis (only the clauses that fit the problem) and the "send me an Action Taken Report" request are added by code from the ladder. Nothing is sent by PayCheck: the worker reads the draft and replies **SEND** (a different word from the YES that confirms a screenshot), which starts the deadline clocks.

Try it: in `scripts/chat.py --fresh`, `/truth swiggy_weekly_missing_bonus`, `yes`, `appeal`, `send`, `status`, `escalate`.

## Languages and voice
Everything PayCheck says comes in **Hindi, Bengali or Kannada** as well as English. Reports are written by the Explainer's model, which works in any language. Every fixed line (help, "is this correct?", deadlines, how to file) is translated by hand in `src/paycheck/i18n.py`, because those lines carry amounts, dates and the reply words, and a model paraphrasing them at run time could change them. Complaints stay in English because they go to the platform. The worker is told this.

- **Keywords in every language**, in their own script, in Latin letters, and as Whisper writes the English word ("YES" said in Hindi comes back as "येस"). A yes word next to a no word ("सही नहीं है") gets "please reply YES or NO" instead of a guess.
- **The language follows the worker**: writing or speaking in Devanagari, Bengali or Kannada script switches the replies, with a note on how to switch back.
- **Voice notes** (`src/paycheck/voice.py`) are transcribed by Whisper (`whisper-large-v3` on Groq's free tier; any OpenAI-compatible endpoint works) and then routed like typed text. The reply shows "🎤 I heard: …", so a misheard YES or SEND is visible. Whisper is given the worker's language once it's known, because left to guess it heard a one-word "भेजो" as Korean.
- **Spoken replies** use the Mac's own voices (Lekha, Piya, Soumya) for the demo. The complaint itself isn't read aloud. On a server without voices the worker still gets the text.

Try it: `uv run python scripts/chat.py --fresh`, then `/truth swiggy_weekly_missing_bonus`, `/speak हाँ, सही है`, `/speak शिकायत लिखो`, `/speak भेजो`. Or type `ಕನ್ನಡ`, `বাংলা`, or any Hindi sentence.

## WhatsApp
`src/paycheck/whatsapp.py` connects PayCheck to the **WhatsApp Cloud API**. Workers send screenshots, voice notes and replies to a WhatsApp number and get the reports, drafts and deadlines back there, plus a voice note when they spoke. `src/paycheck/channel.py` is the part every chat app shares (download media, ask the Orchestrator, split long replies, speak), so another channel is one small class.

- The webhook (`POST /whatsapp`) **checks Meta's signature** on every call (`WHATSAPP_APP_SECRET`) and refuses anything unsigned. Without the secret configured it accepts nothing.
- It answers Meta at once and does the work in the background, because reading a screenshot takes longer than Meta waits. **Redelivered messages are dropped by id**, so a retried YES or SEND never counts twice.
- A screenshot shared as a file is treated as a photo. Stickers, locations and other types get the help text. Read receipts are ignored.
- If a download or the Orchestrator fails, the worker still gets a "please try again" in their language.

Setting up Meta's free test number and a tunnel takes about 15 minutes: see [docs/SETUP.md](docs/SETUP.md#5-a-real-phone-whatsapp-and-the-shift-logger).

## Shift logger (the worker's own trips)
The payout screen only shows the platform's numbers. The shift logger records the worker's own: a small web app (PWA) at `/shift` that the rider keeps open during a shift. For each order they tap **Got an order → Reached restaurant → Picked up → Delivered**, and the phone logs where they are. `src/paycheck/gps.py` turns that into the same three numbers an order has: **pickup km, drop km and waiting minutes**. The Auditor compares them with what was paid (see below).

- **Getting the link:** the worker sends **TRIPS** to the bot and gets a private link. The secret is in the link's `#fragment`, which browsers never send to servers, and only its SHA-256 hash is stored. Sending TRIPS again replaces the link and turns the old one off.
- **Consent comes first:** a screen in the worker's language says what is recorded (location only while a shift is on, plus the taps), why, who sees it (only the worker and PayCheck, never the platforms), and how to stop. The server refuses GPS from anyone who hasn't agreed to the current consent text. **"Stop sharing" deletes every point and tap.**
- **Numbers that err low:** fixes the phone rates worse than 50 m are dropped, as are jumps faster than 120 km/h. Moves under 15 m count as jitter, holes in the track are bridged with a straight line, and waiting minutes are rounded down. Legs with holes are marked incomplete. A claim built on these numbers never asks for more than the rider actually rode.
- **Works with bad signal:** points and taps queue on the phone and are sent in batches. A batch sent twice is stored once. The service worker lets the page open offline.
- **Limits:** a web page only gets GPS while it's on screen (it asks the phone to keep the screen awake), and phones only share location with `https` pages. One order at a time for now (batched orders come later).

Try it: start the server, send `TRIPS` in `scripts/chat.py`, and open the link. On a phone, set `PUBLIC_URL` to the tunnel URL from the WhatsApp setup.

**Checking an order against the GPS.** When a worker confirms an order screenshot, the Auditor looks for the logged trip that is that order. It matches on the order number if the worker typed it, otherwise on time, but only when exactly one trip on that platform was delivered within 5 minutes of the screen's time. A wrong match would claim money for someone else's ride. Two new findings follow:
- **km undercounted:** the phone logged more paid km (drop, or pickup + drop, as the card says) than the screen counts. A rider's route can be a bit longer than the map's for good reasons, so the gap must be over 0.5 km and over 10%. Only legs tracked end to end count.
- **wait undercounted:** the rider waited at least 2 minutes longer than the screen says.

Each claims only what the GPS adds on top of the screen's own numbers. If the screen already shows a shortfall, that finding asks for it and the GPS one asks for the rest, never both.

## The Coach
`src/paycheck/coach.py`, plain arithmetic like the Auditor. **EARNINGS** gives the last 30 days' net ₹/hour after fuel (`FUEL_COST_PER_KM`, default ₹2.50 for a petrol bike), by time of day (morning, lunch, afternoon, dinner, late night) and by the area the order was picked up in (approximate Bengaluru area centres in `data/zones/bengaluru.json`). Each order counts the time from the previous delivery (or the shift start) to its own delivery, and fuel for every km in that time. Waiting for an order is part of what it cost. Orders logged without a pay screenshot are left out and counted, never guessed. A "best time" appears only once two time slots have at least 3 orders each.

**DAYS** counts days toward gig-worker social security under the Code on Social Security, 2020 and the Social Security (Central) Rules, 2026: **90 days with one app, or 120 across apps**, in a financial year (from 1 April). A day counts if the rider earned anything on that app that day, and two apps on one day count twice. The reply always nudges **e-Shram** registration (eshram.gov.in, helpline 14434). The rules and their sources are in `data/social_security.json`. PayCheck can only count days it has seen (logged trips or order screenshots), and it says so.

## Collective Insights
One rider can appeal a missing ₹40, but nobody can appeal a rate card, and one rider can't tell bad luck from a platform's map that's wrong for a whole area. `src/paycheck/collective.py` (plain arithmetic, no model) pools every confirmed audit and looks for what only many audits show.

- **The pool is anonymised before anything is counted.** Each confirmed audit adds one record: platform, day, time-of-day slot, pickup area (only if the shift logger was on), pay, time, km and the findings. There are no names, phone numbers, order ids, coordinates or clock times. A rider is a salted hash, used only to count distinct riders. **Nothing is reported about fewer than 5 riders** (k-anonymity). `Memory.leave_pool()` takes a worker's records back out.
- **Rate changes:** for every rate card that got worse, net ₹/hour after fuel in the 28 days before and after, overall and per area. Only riders who worked both before and after count, so a change in who works there can't fake the effect or hide it.
- **Patterns:** a kind of underpayment on at least 5% of an area's checks and at least twice the rate in the rest of the platform, or across the whole platform if it's everywhere. Reported with the week it started. GPS-only findings are rated against GPS-logged orders only.
- **The brief:** `brief()` writes it as plain-English evidence for a union, the Welfare Board or the press. Every number is computed.

**The simulated city** (`src/paycheck/simulate.py`). Real data from hundreds of riders doesn't exist yet, so PayCheck makes it: 200 Bengaluru riders over 12 weeks (~171k orders), on one or two apps, three in four using the shift logger. Every order goes through the real Auditor. Four ways of underpaying are planted and recorded as ground truth, and the tests check that the Collective finds exactly those, in the right areas and weeks:

| Planted | Found as |
|---|---|
| Swiggy stops counting the wait at 10 min in Koramangala and HSR Layout, from 17 Aug | wait undercounted on 12–13% of GPS-logged orders there (2–3% elsewhere), since the week of 17 Aug |
| Zomato's map pays about a third fewer km in Whitefield and Marathahalli | km undercounted on 42% of GPS-logged orders there (4% elsewhere), from the start |
| Zepto pays ₹15 where its minimum is ₹20, from 7 Sep | below minimum on 7% of all Zepto screens, every area, since the week of 7 Sep |
| An odd unpaid wait on 2% of Swiggy orders | not reported: noise |

The Blinkit rate card (illustrative, ₹25 → ₹15 minimum on 1 Sep) shows as net ₹/hour after fuel falling 38% (₹79 → ₹49) for the 29 riders who worked both before and after. These numbers come from the simulation's pay model, not from real riders.

Try it: `uv run python scripts/simulate.py` (a few seconds; writes `data/simulated.db`), then `uv run python scripts/collective.py` (add `--json report.json` for the dashboard).

## Dashboard
A Next.js app in `dashboard/` (see its README to run it), over a small API in `src/paycheck/dashboard.py`. Three pages, three kinds of access:

- **A rider's own page** (`/me`). The rider sends **PAGE** and gets a private link: the secret is in the `#fragment` (never sent to a server or logged) and only its hash is stored, like the shift-logger link but separate from it. It shows what PayCheck found they're owed, each complaint on its Karnataka ladder with the dates that matter, and every check. In Hindi, Bengali or Kannada; the complaint itself and the Auditor's working stay English.
- **Collective evidence** (`/collective`), public because it's built only from the anonymised pool and never shows fewer than 5 riders: the areas of Bengaluru as a transit-style map (no map tiles, so nothing about who's looking leaves the server), the underpayment patterns with the week they started, what each rate cut did to net ₹/hour for the same riders, and the plain-text evidence brief to copy. Point `COLLECTIVE_DB` at `data/simulated.db` to show the simulated city (the page says so).
- **Agents, live** (`/live`), for the operator (`DASHBOARD_TOKEN`): a demo chat that sends mock screenshots and replies through the real agents, beside every agent's steps as they happen (server-sent events). It shows where code decides (Orchestrator, Auditor, Collective) and where a model only writes (Evidence, Explainer, Advocate). Steps are kept in memory only, and a rider shows as a short tag salted per server start, never their number.

## Privacy, safety and limits
Riders are trusting this with their pay, their phone number and, if they turn it on, where they ride. What the code does about it:

- **Personal numbers are masked** in everything that leaves a worker's own records: the live agents view and every server log line, tracebacks included (`src/paycheck/redact.py`). Phone numbers, Aadhaar, PAN, card numbers, e-mail and UPI ids become `[phone]`, `[number]` and so on. The patterns err on the side of masking: hiding an order number in a log costs nothing, missing an Aadhaar number is a leak.
- **The collective pool holds no identities**: no names, numbers, order ids, coordinates or clock times, a salted hash per rider, and nothing shown about fewer than 5 riders.
- **Links, not accounts.** The page and shift-logger links carry a random secret in the `#fragment` (never sent to a server), only its hash is stored, and a new link turns the old one off.
- **Rate limits** (`src/paycheck/limits.py`): 20 messages a minute and 300 a day per worker, 60 screenshots and 100 voice notes a day (each one costs model quota). A worker over a limit is told once, in their language, then not answered until the window passes. The API allows 120 requests a minute per address, and 10 wrong link tokens a minute locks that address out for the minute.
- **Bad input is refused, not crashed on**: files over 10 MB (images) or 16 MB (audio) are refused before downloading when Meta says the size, a message is read up to 2,000 characters, a body that isn't JSON is a 400, and a message in a shape we don't know is skipped while the rest of the webhook is handled (a 500 would make Meta resend it for days).
- **Every failure still gets a reply** in the worker's language: model down, download failed, file too big, too many messages. Model calls time out after 120 s with 3 retries (`LLM_TIMEOUT`, `LLM_MAX_RETRIES`).
- **One worker's slow screenshot doesn't stall the others.** Each worker's messages are handled in order (a YES never overtakes the screenshot it confirms), different workers in parallel. The shared SQLite connection is guarded by a lock in `Memory`, and WAL mode lets the shift logger and dashboard read while the bot writes.

Known limits: rate-limit counts live in memory, so they reset on restart and assume one server process. Screenshots go to whichever vision model is configured; a free cloud tier may keep them, which is why the demo uses mock screens and a local model is the default.

## Principles
- The LLM never does pay math. All arithmetic lives in the deterministic Auditor.
- We use only data the worker uploads or logs, with consent. There is no platform scraping.
- Collective numbers are anonymised, and never shown for fewer than 5 riders.
- A human approves every appeal before it is sent.

MIT licensed. Third-party licenses (all permissive for this use) are listed in [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md).
