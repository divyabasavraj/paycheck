"""Chat with PayCheck in the terminal, the way a worker will on WhatsApp (Day 11).

Run: uv run python scripts/chat.py                    # memory in data/paycheck.db
     uv run python scripts/chat.py --worker ravi      # talk as another worker
     uv run python scripts/chat.py --fresh            # throwaway in-memory database

Type a message, or send a screenshot with:
  /image data/mock_screens/swiggy_weekly_missing_bonus.png    (live vision read)
  /truth swiggy_weekly_missing_bonus                          (mock ground truth, no vision call)
"""

import argparse
import json
from pathlib import Path

from paycheck.evidence import EvidenceResult, ScreenType
from paycheck.memory import DEFAULT_DB, Memory
from paycheck.orchestrator import Message, Orchestrator
from paycheck.schemas import Order, PayoutStatement

MOCKS = Path(__file__).resolve().parent.parent / "data" / "mock_screens"

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--worker", default="demo-worker")
parser.add_argument("--fresh", action="store_true", help="don't touch data/paycheck.db")
args = parser.parse_args()

truths: dict[bytes, str] = {}  # fake image bytes → mock name, for /truth


def read_screen(image: bytes, mime: str) -> EvidenceResult:
    if image in truths:
        data = json.loads((MOCKS / f"{truths[image]}.json").read_text())
        if "order_id" in data:
            return EvidenceResult(screen_type=ScreenType.ORDER, order=Order(**data))
        return EvidenceResult(screen_type=ScreenType.PAYOUT_STATEMENT, statement=PayoutStatement(**data))
    return default_bot.read_screen(image, mime)


memory = Memory(":memory:" if args.fresh else DEFAULT_DB)
default_bot = Orchestrator(memory)
bot = Orchestrator(memory, read_screen=read_screen)
print(f"PayCheck chat as '{args.worker}'. Ctrl-D to quit.\n")

while True:
    try:
        line = input("you> ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        break
    if line.startswith("/image "):
        path = Path(line.removeprefix("/image ").strip())
        mime = "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
        message = Message(worker_id=args.worker, image=path.read_bytes(), mime=mime)
    elif line.startswith("/truth "):
        name = line.removeprefix("/truth ").strip()
        truths[key := f"truth:{name}".encode()] = name
        message = Message(worker_id=args.worker, image=key)
    elif line:
        message = Message(worker_id=args.worker, text=line)
    else:
        continue
    reply = bot.handle(message)
    print(f"\n[{reply.agent}]\n{reply.text}\n")
