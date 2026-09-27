"""Run the Evidence agent on screenshots and print what it extracted.

Run: uv run python scripts/extract.py                      # all mock screens
     uv run python scripts/extract.py path/to/screen.png   # one image
"""

import sys
from pathlib import Path

from openai import APIError

from paycheck.evidence import EvidenceError, confirmation_text, extract

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"

paths = [Path(p) for p in sys.argv[1:]] or sorted(MOCKS.glob("*.png"))
for path in paths:
    mime = "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    print(f"\n=== {path.name}")
    try:
        result = extract(path.read_bytes(), mime=mime)
    except (EvidenceError, APIError) as e:
        print("  ERROR:", e)
        continue
    print(result.model_dump_json(indent=2, exclude_none=True))
    print("\n--- message to the worker ---\n" + confirmation_text(result))
