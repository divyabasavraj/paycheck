# Demo video: script and shot list (3 minutes)

**The story:** Sunil (made up) came to Bengaluru from Darbhanga, Bihar, and rides for Swiggy and Blinkit around Koramangala. He reads Hindi, not English. Last week Swiggy didn't pay a ₹600 bonus he earned, and Blinkit quietly cut its per-order minimum. PayCheck finds both, tells them apart, and takes the Swiggy one up the Karnataka ladder to the IDRC.

**What viewers should leave with:** (1) the math is code, not a model, (2) the rider approves every step, in their own language, (3) a ₹600 bonus and a rate cut are different problems, so one gets an appeal and the other gets collective evidence.

Everything on screen is real code running. The screenshots are the mock ones (ground truth, so the take is the same every time), the dates are pinned to the week after the mock payout, and the city in `/collective` is the simulation. The video says so on screen.

## Before recording
1. **Data.** `uv run python scripts/simulate.py` (the city for `/collective`). Clear the old demo rider: `rm -f data/paycheck.db*` (only demo data lives there).
2. **`.env`:** `COLLECTIVE_DB=data/simulated.db`, a `DASHBOARD_TOKEN`, and `DEMO_TODAY=2026-09-23` so the dashboard's deadline dates match the chat's. Remove `DEMO_TODAY` afterwards.
3. **Dry run** with no model: `uv run python scripts/demo.py --auto --offline`. It should end with a `/me#t=…` link.
4. **Model or not.** With a model, the reports are written by Nemotron (the wording changes between takes, the amounts can't). `--offline` uses the checked templates, which read just as well and never stall on a busy free tier. **Record offline**, and mention that the model writes them normally.
5. **Screen.** Terminal at 20pt or more, dark theme, about 100 columns wide. Browser at 125% zoom, one tab each for `/collective`, `/live` and the `/me` link. Notifications off.
6. **Tools.** QuickTime (File → New Screen Recording) or OBS. Record narration separately (about 420 words, so read it at a calm pace) and lay the screen under it; it is easier than talking while typing.

## Shot list
| Time | On screen | Narration |
|---|---|---|
| 0:00–0:15 | Title card: "PayCheck: an AI union rep for India's delivery riders". Then a payout screenshot (`data/mock_screens/swiggy_weekly_missing_bonus.png`) full screen | "India has millions of delivery riders. Their pay is a screen they can't check: bonuses, deductions, rate cards that change overnight. And many don't read English." |
| 0:15–0:25 | Caption: "Sunil, Bengaluru. Swiggy and Blinkit. Hindi." | "Meet Sunil. He rides for Swiggy and Blinkit in Bengaluru, and he writes in Hindi." |
| 0:25–0:40 | `uv run python scripts/demo.py --offline --db data/paycheck.db`. Beats 1–2: Hindi greeting, then the Swiggy screenshot is read back | "He sends PayCheck his payout screenshot on WhatsApp. A vision model reads it, but nothing is audited until Sunil confirms what it read." |
| 0:40–1:00 | Beat 3: "हाँ, सही है" → **₹600 owed**. Zoom on the finding | "41 orders against a 40-order target, and the ₹600 bonus was never paid. That number comes from plain Python checking Swiggy's own rules. No model does the math, and a model that writes the report can't add a rupee the audit didn't find." |
| 1:00–1:25 | Beats 4–5: "शिकायत लिखो" → English draft; "भेजो" → filed, deadline clocks | "He asks for a complaint. PayCheck drafts it in English for the platform and explains it in Hindi for him. Nothing goes out until he replies SEND. Then the clocks start, including Karnataka's seven-working-day window to reach the dispute committee." |
| 1:25–1:55 | Beats 6–8: two days later, "स्टेटस", "आगे" → IDRC complaint with Section 22, "भेजो" → Action Taken Report due 13 Oct | "Two days on, still unpaid. One word moves it up the ladder: a complaint to Swiggy's Internal Dispute Resolution Committee, which Karnataka's 2025 gig-worker law requires. The legal basis is added by code from a sourced file, never written by the model. PayCheck now tracks when Swiggy owes him a written answer." |
| 1:55–2:15 | Beats 9–10: Blinkit screenshot → "paid by the rules, but the rules got worse: ₹960 less" | "Blinkit is different. He was paid by the rules, but the minimum per order dropped from ₹25 to ₹15. That's not something one rider can appeal, so PayCheck adds it, anonymised, to evidence from many riders." |
| 2:15–2:40 | Browser `/collective`: the area map, then the Blinkit rate-cut row (₹/hour −38%) and a pattern (Swiggy waits in Koramangala). Caption: "Simulated city: 200 riders, 12 weeks" | "Here's what that pool shows, in a simulated city of 200 riders. Blinkit's cut took net pay per hour down 38% for the same riders. And from one week in August, Swiggy stopped counting waiting time past ten minutes in two areas. No single rider could prove that. Together they can, and nothing is shown about fewer than five riders." |
| 2:40–2:52 | Beats 11–12, then the `/me` link in the browser: what's owed, the IDRC ladder with dates, in Hindi | "Sunil gets his own private page: what he's owed and where each complaint stands." |
| 2:52–3:00 | `/live` for a second (agents' steps streaming), then end card: repo link, "629 tests · runs on a free or local model" | "PayCheck. Code does the math, the rider decides, and the evidence adds up." |

## If the phone test (Day 20) is done first
Swap 0:25–1:55 for a screen recording of WhatsApp on the phone (scrcpy for Android, or QuickTime with an iPhone over a cable), sending the same lines, with `DEMO_TODAY=2026-09-21` on the server. A voice note for "हाँ, सही है" shows Whisper and the spoken Hindi reply. The terminal take stays as the fallback.

## Optional voice take
`uv run python scripts/demo.py --offline --voice` speaks each of the rider's lines with the Mac's Hindi voice, sends it through Whisper (needs `GROQ_API_KEY`), and plays PayCheck's spoken reply. Good for a 5-second cutaway in the 0:40 beat ("🎤 I heard: हाँ, सही है").

## Lines to have ready for questions
- *Why not let the LLM do it?* A wrong rupee accuses a platform or cheats a rider. Models read screens and write words, and code checks both.
- *Is the data real?* The screenshots, rate cards and city are mock or illustrative, and are labelled as such. The law, deadlines and escalation ladder are real and sourced (`data/escalation/karnataka.json`).
- *Privacy?* Phone numbers are masked in logs, the pool has no identities, and nothing is reported about fewer than 5 riders (README, "Privacy, safety and limits").
