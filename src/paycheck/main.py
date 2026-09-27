from fastapi import FastAPI

from paycheck.config import settings

app = FastAPI(title="PayCheck", description="AI union rep for gig workers")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "llm_endpoint": settings.llm_base_url, "llm_local": settings.is_local}
