"""Check the configured LLM endpoint: list models and say hello with the text model.

Run: uv run python scripts/check_llm.py [--provider gemini|groq|nvidia|ollama|nebius]
"""

import argparse
import re

from paycheck.config import PROVIDERS, settings, use_provider
from paycheck.llm import chat, get_client

parser = argparse.ArgumentParser()
parser.add_argument("--provider", choices=PROVIDERS, help="override LLM_BASE_URL/LLM_API_KEY from .env")
args = parser.parse_args()
if args.provider:
    use_provider(args.provider)

print(f"Endpoint: {settings.llm_base_url}")
model_ids = sorted(m.id for m in get_client().models.list())
print(f"{len(model_ids)} models available:")
for m in model_ids:
    tag = "  (vision)" if re.search(r"vl|vision|omni|llava|gemma3|minicpm", m, re.IGNORECASE) else ""
    print(f"   {m}{tag}")

for name, value in (("TEXT_MODEL", settings.text_model), ("VISION_MODEL", settings.vision_model)):
    status = "ok" if value in model_ids else "NOT FOUND — pick one from the list above"
    print(f"{name} = {value or '(unset)'}  [{status}]")

if settings.text_model in model_ids:
    print(f"\nHello from {settings.text_model}:")
    print(chat("In one sentence, say hello to an Indian delivery rider.", max_tokens=200))
