"""Client for any OpenAI-compatible LLM endpoint (Ollama, NVIDIA build, Nebius Token Factory)."""

from openai import OpenAI

from paycheck.config import settings


def get_client() -> OpenAI:
    if not settings.llm_api_key and not settings.is_local:
        raise RuntimeError("LLM_API_KEY is not set — copy .env.example to .env and fill it in")
    # The SDK retries 429/5xx with exponential backoff; shared/free endpoints hit these often.
    # Both limits are settings (LLM_TIMEOUT, LLM_MAX_RETRIES): a worker is waiting in the chat.
    return OpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key or "local",  # Ollama ignores the key but the SDK requires one
        max_retries=settings.llm_max_retries,
        timeout=settings.llm_timeout,
    )


def chat(prompt: str, model: str | None = None, **kwargs) -> str:
    response = get_client().chat.completions.create(
        model=model or settings.text_model,
        messages=[{"role": "user", "content": prompt}],
        **kwargs,
    )
    return response.choices[0].message.content or ""
