"""The PayCheck server: a health check, the WhatsApp webhook, the shift logger (/shift) and the
dashboard's API (/api, for the Next.js app in dashboard/).

Run: uv run uvicorn paycheck.main:app --port 8000
"""

import json
import logging
from functools import cache

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from paycheck import dashboard, shift
from paycheck.channel import Seen, respond
from paycheck.config import settings
from paycheck.memory import Memory
from paycheck.orchestrator import Orchestrator
from paycheck.whatsapp import WhatsApp, parse_webhook, verify_signature

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="PayCheck", description="AI union rep for gig workers")
seen = Seen()
app.include_router(shift.router)
app.include_router(dashboard.router)
app.mount("/shift", shift.app, name="shift")
# The dashboard runs on its own origin (Next.js); only it may call the API from a browser.
app.add_middleware(CORSMiddleware, allow_origins=[settings.dashboard_url.rstrip("/")],
                   allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])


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
    for incoming in parse_webhook(json.loads(body)):
        if seen.first_time(incoming.message_id):
            background.add_task(respond, bot, channel, incoming)
    return {"status": "ok"}
