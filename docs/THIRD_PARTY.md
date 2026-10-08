# Third-party licenses

PayCheck itself is MIT (`LICENSE`). Checked on 8 Oct 2026 with `pip-licenses` (Python runtime dependencies, from `uv export --no-dev`) and `license-checker-rseidelsohn --production` (the dashboard). Nothing below stops PayCheck being used, changed or shared under MIT.

## Python (runtime)
| License | Packages |
|---|---|
| MIT | fastapi, pydantic, pydantic-core, pydantic-settings, anyio, ddgs, jiter, h11, httptools, primp, PyYAML, truststore, watchfiles, annotated-types, annotated-doc, typing-inspection |
| BSD-3-Clause | httpx, httpcore, starlette, uvicorn, click, idna, lxml, python-dotenv, websockets, httpx2, httpcore2 |
| Apache-2.0 | openai |
| Apache-2.0 or MIT | sniffio, uvloop |
| MIT-CMU (HPND) | pillow |
| PSF-2.0 | typing-extensions |
| MPL-2.0 | certifi |

**certifi** (MPL-2.0) is copyleft per file: changes to certifi's own files would have to be shared. PayCheck uses it unmodified, so nothing applies. Dev-only: pytest (MIT).

## Dashboard (npm, production)
MIT 11, Apache-2.0 5, ISC 2, BSD-3-Clause 1, 0BSD 1, plus:
- **@img/sharp-libvips-*** (LGPL-3.0-or-later): a prebuilt image library that Next.js installs as an optional dependency for image optimisation. It is loaded at run time, not compiled into PayCheck, and not in this repo, which is what the LGPL allows.
- **caniuse-lite** (CC-BY-4.0): browser-support data used at build time. Attribution: the [Can I use](https://caniuse.com) project.

## Fonts
**Anek** (Latin, Devanagari, Bangla, Kannada) by Ek Type, SIL Open Font License 1.1. Downloaded at build time by `next/font` and served from the dashboard's own origin.

## Models and services (called, not shipped)
PayCheck calls these over the network and includes none of their weights or code. Their terms apply to whoever runs it with them.
- **NVIDIA Nemotron** (build.nvidia.com): NVIDIA Open Model License and the API's terms.
- **Qwen2.5-VL 7B** through Ollama: Apache-2.0.
- **Whisper large-v3** (OpenAI, served by Groq): MIT weights; Groq's API terms.
- **WhatsApp Cloud API** (Meta): Meta's platform terms and WhatsApp Business policy.
- **DuckDuckGo search** (through `ddgs`), **Jina Reader**, and optionally **Tavily**: their own terms. The Researcher stores short quotes with their source links.

## Data in this repo
- `data/mock_screens/`: made for PayCheck (`scripts/make_mock_screenshots.py`); no real rider's data.
- `data/rate_cards.json`: illustrative rates, marked as such, not any platform's published card.
- `data/escalation/karnataka.json`, `data/social_security.json`: deadlines and rules with a source link per fact, from public government and news pages.
- `data/zones/bengaluru.json`: approximate area centres, typed in by hand.
