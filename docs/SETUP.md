# Setting up PayCheck

From a fresh clone to each part running. Every step after the first is optional: the tests and the terminal chat need no model, no keys and no network.

| You want | Steps |
|---|---|
| Run the tests, chat in the terminal with mock screens | 1 |
| Read real screenshots, get model-written reports | 1, 2 |
| Voice notes | 1, 2, 3 |
| The dashboard with the simulated city | 1, 4 |
| WhatsApp and the shift logger on a real phone | 1, 2, 5 |

## 1. The basics
You need **Python 3.12+** with [uv](https://docs.astral.sh/uv/), and **Node 20+** for the dashboard (developed on Python 3.12.13 and Node 24).

```bash
git clone <repo> paycheck && cd paycheck
uv sync
cp .env.example .env
uv run pytest                                  # 629 tests, about 7 s, no network
uv run python scripts/chat.py --fresh          # terminal chat; --fresh = throwaway database
```
In the chat: `/truth swiggy_weekly_missing_bonus` sends a mock screen's ground truth (no vision call), then `yes`, `appeal`, `send`, `status`, `hindi`, `history`. With `TEXT_MODEL` empty, reports and complaints come from fixed templates.

## 2. A model
Any OpenAI-compatible endpoint works. Set three or four lines in `.env`:

| Provider | `LLM_BASE_URL` | `LLM_API_KEY` | Models used in development |
|---|---|---|---|
| Ollama (default: local, free, private) | `http://localhost:11434/v1` | empty | `VISION_MODEL=qwen2.5vl:7b` (`ollama pull qwen2.5vl:7b`) |
| NVIDIA build (free key at build.nvidia.com) | `https://integrate.api.nvidia.com/v1` | `nvapi-...` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` for both |
| Gemini, Groq | see `PROVIDERS` in `src/paycheck/config.py` | their free-tier key | |

`TEXT_MODEL` writes the reports and complaint bodies, `VISION_MODEL` reads screenshots. Check with `uv run python scripts/check_llm.py`, then read every mock screen with `uv run python scripts/extract.py`.

`LLM_TIMEOUT` (default 120 s) and `LLM_MAX_RETRIES` (3) bound each call. Raise the timeout if a large local model is slow on its first, cold load.

Screenshots go to whichever vision model you set. A free cloud tier may keep what it's sent, so use mock screens (in `data/mock_screens/`) or a local model for anything real.

## 3. Voice
Voice notes are transcribed by Whisper on any OpenAI-compatible `/audio/transcriptions` endpoint. The default is Groq's free tier: set `GROQ_API_KEY` (or `ASR_API_KEY`). Spoken replies use the Mac's built-in voices (`say`, with Lekha, Piya and Soumya for Hindi, Bengali and Kannada). On a server without them the worker still gets the text.

Try it: `/speak हाँ, सही है` in the terminal chat.

## 4. The dashboard
```bash
uv run python scripts/simulate.py              # 200 riders × 12 weeks → data/simulated.db (a few seconds)
```
In `.env`: `COLLECTIVE_DB=data/simulated.db`, and any long random string as `DASHBOARD_TOKEN` (it turns on the live view; empty keeps it off). For example: `python3 -c "import secrets; print(secrets.token_urlsafe(24))"`.

```bash
uv run uvicorn paycheck.main:app --port 8000   # terminal 1
cd dashboard && cp .env.example .env.local && npm install && npm run dev   # terminal 2 → http://localhost:3000
```
- `/collective` is public.
- `/live` asks for the `DASHBOARD_TOKEN`, then lets you send mock screens and replies through the real agents while each step streams beside them.
- `/me` opens from the link the bot sends for **PAGE**.

## 5. A real phone: WhatsApp and the shift logger
Phones only give GPS to `https` pages, and Meta only calls `https` webhooks, so expose the server with a tunnel:

```bash
uv run uvicorn paycheck.main:app --port 8000
cloudflared tunnel --url http://localhost:8000      # or: ngrok http 8000
```
Set `PUBLIC_URL` (shift-logger links) to the tunnel's `https://...trycloudflare.com` address, and `DASHBOARD_URL` to wherever the dashboard runs. Restart the server after changing `.env`.

**WhatsApp test number** (about 15 minutes, needs a Meta developer account):
1. [developers.facebook.com](https://developers.facebook.com) → **Create app** → the WhatsApp / business use case → add **WhatsApp**.
2. **WhatsApp → API Setup**: copy the temporary access token (valid 24 hours) into `WHATSAPP_TOKEN` and the test **Phone number ID** into `WHATSAPP_PHONE_NUMBER_ID`. Add your own phone as a recipient (up to 5).
3. **App settings → Basic**: copy the **App secret** into `WHATSAPP_APP_SECRET`. Choose any string for `WHATSAPP_VERIFY_TOKEN`.
4. **WhatsApp → Configuration → Webhook**: callback `https://<tunnel>/whatsapp`, the same verify token, then subscribe to **messages**.
5. From your phone, send "hi" to the test number. Then a screenshot, `YES`, `APPEAL`, `SEND`, a voice note, `TRIPS` (opens the shift logger), `PAGE`.

`GET /health` shows whether WhatsApp is configured. Without `WHATSAPP_APP_SECRET` the webhook refuses everything: it never accepts unsigned messages.

**Rate limits and the tunnel.** API limits count per client address. uvicorn takes the real address from the tunnel's `X-Forwarded-For` only when the proxy connects from an address it trusts (`--forwarded-allow-ips`, default `127.0.0.1`, which is right for a tunnel on the same machine). Behind a hosted proxy, set it to that proxy's address. Never set it to `*` on a server reachable directly, or anyone can choose their own address.

## Deploying
PayCheck is one Python process and one SQLite file, plus the static dashboard:
- **Backend:** any host that runs a long-lived Python process with a persistent disk (a small VM, Fly.io or Railway with a volume). Serverless functions don't fit: the WhatsApp webhook finishes its work in a background thread after answering Meta, and SQLite needs a disk that persists. Run one process. Rate-limit counts and the live view live in memory.
- **Dashboard:** `npm run build` and serve it anywhere (Vercel, or `next start`), with `NEXT_PUBLIC_PAYCHECK_API` pointing at the backend. Set the backend's `DASHBOARD_URL` to the dashboard's address: CORS and the PAGE link use it.
- **Secrets** stay in the host's environment settings, never in the repo (`.env` is gitignored). For Meta, a system-user token replaces the 24-hour one.

## Environment variables
| Variable | Default | What it does |
|---|---|---|
| `LLM_BASE_URL`, `LLM_API_KEY` | Ollama, empty | the model endpoint |
| `TEXT_MODEL`, `VISION_MODEL` | empty | empty text model = fixed templates |
| `LLM_TIMEOUT`, `LLM_MAX_RETRIES` | 120, 3 | per model call |
| `ASR_BASE_URL`, `ASR_API_KEY`, `ASR_MODEL` | Groq, `GROQ_API_KEY`, whisper-large-v3 | voice notes |
| `TAVILY_API_KEY` | empty | optional; without it the Researcher uses DuckDuckGo + Jina Reader |
| `NVIDIA_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY` | empty | for `--provider` in the scripts |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` | empty | WhatsApp Cloud API |
| `WHATSAPP_API_VERSION` | v23.0 | Graph API version |
| `PUBLIC_URL` | `http://localhost:8000` | where shift-logger links point |
| `DASHBOARD_URL` | `http://localhost:3000` | where PAGE links point; the only origin CORS allows |
| `DASHBOARD_TOKEN` | empty | operator token for `/live`; empty = off |
| `COLLECTIVE_DB` | empty (= `data/paycheck.db`) | which pool `/collective` shows |
| `FUEL_COST_PER_KM` | 2.50 | the Coach's fuel cost |
| `DEMO_TODAY` | empty (= the real date) | pins "today" for complaint deadlines while recording the demo ([DEMO.md](DEMO.md)); never in production |

## Useful scripts
| Script | Does |
|---|---|
| `scripts/chat.py` | terminal chat, as a worker would on WhatsApp |
| `scripts/check_pay.py <png>` | one screenshot end to end: read, confirm, audit, explain |
| `scripts/audit_mocks.py` | the Auditor's findings for every mock screen |
| `scripts/score_evidence.py` | vision-model accuracy on the labelled mocks (the model comparison) |
| `scripts/research.py law --state karnataka` | the Rights Researcher; `--demo` for everything the demo uses |
| `scripts/simulate.py`, `scripts/collective.py` | the simulated city, then the Collective's report on it |
| `scripts/make_mock_screenshots.py` | regenerates the mock screens |
