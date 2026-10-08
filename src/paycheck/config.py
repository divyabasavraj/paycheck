from datetime import date
from decimal import Decimal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """LLM provider settings. Any OpenAI-compatible endpoint works:
    Ollama on this Mac (default, free, private), NVIDIA build, or Nebius Token Factory."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_base_url: str = "http://localhost:11434/v1"  # Ollama
    llm_api_key: str = ""  # not needed for local Ollama
    text_model: str = ""
    vision_model: str = ""
    tavily_api_key: str = ""
    # How long one model call may take, and how often a 429/5xx is retried. A worker waits for
    # the answer in a chat, so this is far below the SDK's 10 minutes. Raise the timeout for a big
    # local model on its first (cold) load.
    llm_timeout: float = 120
    llm_max_retries: int = 3

    # Voice notes → text: any OpenAI-compatible /audio/transcriptions endpoint.
    # Default Groq Whisper (free tier). Its key falls back to GROQ_API_KEY.
    asr_base_url: str = "https://api.groq.com/openai/v1"
    asr_api_key: str = ""
    asr_model: str = "whisper-large-v3"

    # WhatsApp Cloud API (Day 11). From the Meta app dashboard: WhatsApp → API Setup, and
    # App settings → Basic for the secret. The verify token is any string you choose.
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_api_version: str = "v23.0"

    # Where workers reach this server, for the shift-logger link the bot sends (Day 12).
    # Phones only share GPS with https pages, so on a phone this is the tunnel or deploy URL.
    public_url: str = "http://localhost:8000"

    # The dashboard (Days 18-19): where workers open their own page (the PAGE link), the operator
    # token for the live "agents thinking" view and the demo sender (unset = both are off), and
    # which database's pool the collective view reads (empty = the main one; the simulated city
    # is data/simulated.db).
    dashboard_url: str = "http://localhost:3000"
    dashboard_token: str = ""
    collective_db: str = ""

    # The Coach's fuel cost (Day 14): petrol about ₹103/L in Bengaluru, a commuter bike about
    # 40-45 km/L, so about ₹2.50 a km. An EV rider would set this much lower.
    fuel_cost_per_km: Decimal = Decimal("2.50")

    # Pins "today" for complaint deadlines (Day 23), so a recorded demo shows the clocks the
    # mock payout dates would really give. Empty = the real date. Never set it in production.
    demo_today: date | None = None

    # Keys for the named providers below (used by --provider in the scripts).
    nvidia_api_key: str = ""
    gemini_api_key: str = ""
    groq_api_key: str = ""

    @property
    def is_local(self) -> bool:
        return "localhost" in self.llm_base_url or "127.0.0.1" in self.llm_base_url


# All of these speak the OpenAI-compatible API, so switching is just a URL + key.
PROVIDERS = {
    "ollama": ("http://localhost:11434/v1", None),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "nvidia_api_key"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini_api_key"),
    "groq": ("https://api.groq.com/openai/v1", "groq_api_key"),
    "nebius": ("https://api.tokenfactory.nebius.com/v1/", "llm_api_key"),
}

settings = Settings()


def today() -> date:
    """Today, or DEMO_TODAY when a demo pins it."""
    return settings.demo_today or date.today()


def use_provider(name: str) -> None:
    """Point `settings` at a named provider (for scripts that compare providers)."""
    base_url, key_field = PROVIDERS[name]
    settings.llm_base_url = base_url
    settings.llm_api_key = getattr(settings, key_field) if key_field else ""
    if key_field and not settings.llm_api_key:
        raise SystemExit(f"{key_field.upper()} is not set in .env")
