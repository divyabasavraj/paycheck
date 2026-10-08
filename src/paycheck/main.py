"""The PayCheck server: a health check, the WhatsApp webhook, the shift logger (/shift) and the
dashboard's API (/api, for the Next.js app in dashboard/).

Run: uv run uvicorn paycheck.main:app --port 8000
"""

import json
import logging
from functools import cache

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from paycheck import dashboard, redact, shift
from paycheck.channel import Seen, respond
from paycheck.config import settings
from paycheck.limits import Limits, RateLimiter
from paycheck.memory import Memory
from paycheck.orchestrator import Orchestrator
from paycheck.whatsapp import WhatsApp, parse_webhook, verify_signature

logging.basicConfig(level=logging.INFO)
# Phone numbers and other personal numbers are masked in every log line (redact.py).
redact.install("", "uvicorn", "uvicorn.error", "uvicorn.access")
app = FastAPI(title="PayCheck", description="AI union rep for gig workers")
seen = Seen()
limits = Limits()  # per worker, for WhatsApp messages


class ApiLimits:
    """Per address, for the dashboard and shift-logger API (see limits.py for the numbers)."""

    def __init__(self):
        self.requests = RateLimiter(120, 60)
        self.bad_tokens = RateLimiter(10, 60)


api_limits = ApiLimits()
app.include_router(shift.router)
app.include_router(dashboard.router)
app.mount("/shift", shift.app, name="shift")
# The dashboard runs on its own origin (Next.js); only it may call the API from a browser.
app.add_middleware(CORSMiddleware, allow_origins=[settings.dashboard_url.rstrip("/")],
                   allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])


@app.middleware("http")
async def limit_api(request: Request, call_next):
    """The client's address comes from the connection, or from the tunnel's X-Forwarded-For when
    uvicorn trusts it (it does for a tunnel on this machine; see --forwarded-allow-ips)."""
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    address = request.client.host if request.client else "unknown"
    if api_limits.bad_tokens.full(address) or not api_limits.requests.allow(address):
        return JSONResponse({"detail": "Too many requests. Please wait a minute and try again."},
                            status_code=429, headers={"Retry-After": "60"})
    response = await call_next(request)
    if response.status_code == 401:
        api_limits.bad_tokens.allow(address)
    return response


@cache
def get_bot() -> Orchestrator:
    return Orchestrator(Memory())


@cache
def get_whatsapp() -> WhatsApp:
    return WhatsApp()


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "llm_endpoint": settings.llm_base_url, "llm_local": settings.is_local,
            "whatsapp": bool(settings.whatsapp_token and settings.whatsapp_app_secret)}


@app.get("/whatsapp", response_class=PlainTextResponse)
def whatsapp_verify(request: Request) -> str:
    """Meta checks the webhook URL once, when it's set up: echo the challenge if the token matches."""
    q = request.query_params
    if (q.get("hub.mode") == "subscribe" and settings.whatsapp_verify_token
            and q.get("hub.verify_token") == settings.whatsapp_verify_token):
        return q.get("hub.challenge", "")
    raise HTTPException(403, "Verify token doesn't match")


@app.post("/whatsapp")
async def whatsapp_message(request: Request, background: BackgroundTasks,
                           bot: Orchestrator = Depends(get_bot), channel: WhatsApp = Depends(get_whatsapp)) -> dict:
    """Answer Meta at once and do the work after: reading a screenshot takes longer than Meta
    waits, and a webhook it thinks failed is sent again."""
    if not settings.whatsapp_app_secret:
        raise HTTPException(503, "WHATSAPP_APP_SECRET is not set")
    body = await request.body()
    if not verify_signature(body, request.headers.get("x-hub-signature-256"), settings.whatsapp_app_secret):
        raise HTTPException(401, "Bad signature")
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Body isn't JSON") from None
    for incoming in parse_webhook(payload if isinstance(payload, dict) else {}):
        if seen.first_time(incoming.message_id):
            background.add_task(respond, bot, channel, incoming, limits=limits)
    return {"status": "ok"}
