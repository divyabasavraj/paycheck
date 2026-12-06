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

- **The model never does pay math, and it can't add a rupee either.** The Auditor is plain Python against dated rate cards. The models read screens and write words. Code checks every ₹ amount they write against the audit, and falls back to a template if one doesn't match ([The Explainer](docs/HOW_IT_WORKS.md#the-explainer)).
- **Measure, then fix in code.** Four vision models were scored on the same labelled screenshots. None refused a blurry image, and they all made the same misses. So the fixes went into code (a sharpness check, sums done in Python, a separate label field), and the same Nemotron model went from 91.8% to 97.6% without being swapped ([Choosing the vision model](docs/HOW_IT_WORKS.md#choosing-the-vision-model)).
- **No LLM where a mistake can't be undone.** The YES that confirms a read and the SEND that approves a complaint are matched by keyword in four languages, never guessed by a model ([The Orchestrator](docs/HOW_IT_WORKS.md#the-orchestrator)).
- **Two kinds of underpayment, two different remedies.** "Paid below the platform's own rules" becomes an individual appeal. "Paid by rules that got worse" becomes collective evidence. Splitting the two is the main product insight ([docs/INDIA_MARKET.md](docs/INDIA_MARKET.md)).
- **Privacy by construction.** The pool holds no identities and shows nothing about fewer than 5 riders. Links keep their secret in the `#fragment`, and personal numbers are masked in every log ([Privacy, safety and limits](docs/HOW_IT_WORKS.md#privacy-safety-and-limits)).
- **A simulation with planted answers.** With no real riders, a simulated city of 171k orders plants four kinds of underpayment, and the tests check that the Collective finds exactly those and ignores the noise ([Collective Insights](docs/HOW_IT_WORKS.md#collective-insights)).
- **Facts from the web are checked against their source.** Every researched fact has to quote its source word for word, with every number inside the quote. Rates found on the web are only ever candidates, which a person must approve ([The Rights Researcher](docs/HOW_IT_WORKS.md#the-rights-researcher)).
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

## Results

**Reading payout screenshots.** Four vision models read the same 8 labelled mock screenshots, one of them deliberately blurry:

| Model | Field accuracy | Refused the blurry screen |
|---|--:|---|
| Gemini 3.5 Flash (free tier) | 98.8% | No |
| Qwen 3.8 27B (Groq, free tier) | 94.1% | No |
| Nemotron 3 Nano Omni 30B | 91.8% | No |
| Qwen2.5-VL 7B (this laptop) | 81.0% | No |
| **Nemotron + code fixes** (sharpness check, sums in Python, separate label field) | **97.6%** | **Yes** |

No model refused an unreadable image, and they all made the same misses, so switching models wouldn't fix them. Fixing them in code did.

**Finding underpayment across riders.** A simulated Bengaluru of 200 riders over 12 weeks (~171k orders, every one through the real Auditor) has four planted kinds of underpayment. The Collective finds the three real ones in the right areas and weeks, and ignores the planted noise:

| Planted | Found as |
|---|---|
| Swiggy stops counting the wait at 10 min in Koramangala and HSR Layout, from 17 Aug | wait undercounted on 12–13% of orders there (2–3% elsewhere), from the week of 17 Aug |
| Zomato's map pays about a third fewer km in Whitefield and Marathahalli | km undercounted on 42% of orders there (4% elsewhere) |
| Zepto pays ₹15 where its minimum is ₹20, from 7 Sep | below minimum on 7% of all Zepto screens, from the week of 7 Sep |
| An odd unpaid wait on 2% of Swiggy orders | not reported: noise |

**How each agent works**, with commands to try each one: [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md). It covers the Auditor, Explainer, Orchestrator, Rights Researcher, Advocate, languages and voice, WhatsApp, the GPS shift logger, the Coach, Collective Insights, the dashboard, and privacy and safety.

## Privacy and safety, in short
- **Personal numbers are masked** in every log and in the live view (phone, Aadhaar, PAN, card, e-mail, UPI).
- **The collective pool holds no identities** and shows nothing about fewer than 5 riders.
- **Links, not accounts:** private links keep their secret in the `#fragment`, which is never sent to a server, and only its hash is stored.
- **Rate limits per worker**, and every failure still gets a reply in the worker's language.
- **GPS only with consent**, and "stop sharing" deletes every point.

Full detail: [docs/HOW_IT_WORKS.md#privacy-safety-and-limits](docs/HOW_IT_WORKS.md#privacy-safety-and-limits).

## Principles
- The LLM never does pay math. All arithmetic lives in the deterministic Auditor.
- We use only data the worker uploads or logs, with consent. There is no platform scraping.
- Collective numbers are anonymised, and never shown for fewer than 5 riders.
- A human approves every appeal before it is sent.

MIT licensed. Third-party licenses (all permissive for this use) are listed in [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md).
