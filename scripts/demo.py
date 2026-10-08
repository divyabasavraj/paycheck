"""Play the demo story for the video (Day 23): a Hindi-speaking Bengaluru rider, Swiggy + Blinkit, up to the IDRC.

Run: uv run python scripts/demo.py                       # press Enter between beats, you set the pace
     uv run python scripts/demo.py --auto --offline      # straight through, no model or network
     uv run python scripts/demo.py --db data/paycheck.db # keep the rider, to show their /me page after
     uv run python scripts/demo.py --voice               # the rider speaks each line (Mac voice → Whisper)

The story and the pinned dates are in src/paycheck/demo.py; the shot list is docs/DEMO.md.
"""

import argparse
import subprocess
import tempfile

from paycheck.demo import STORY, Clock, demo_bot, message
from paycheck.i18n import script_language
from paycheck.memory import Memory
from paycheck.orchestrator import Message
from paycheck.voice import speak

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--auto", action="store_true", help="don't wait for Enter between beats")
parser.add_argument("--offline", action="store_true", help="templates instead of the writing models")
parser.add_argument("--voice", action="store_true", help="send the rider's lines as voice notes, play the replies")
parser.add_argument("--db", default=":memory:", help="SQLite file to keep the rider in (default: throwaway)")
parser.add_argument("--worker", default="demo-sunil")
args = parser.parse_args()

clock = Clock(STORY[0].on)
memory = Memory(args.db)
bot = demo_bot(memory, clock, offline=args.offline)
BOLD, DIM, OFF = "\033[1m", "\033[2m", "\033[0m"


def play(audio: bytes) -> None:
    with tempfile.NamedTemporaryFile(suffix=".m4a") as f:
        f.write(audio), f.flush()
        subprocess.run(["afplay", f.name])


for n, beat in enumerate(STORY, 1):
    clock.day = beat.on
    print(f"{DIM}── {n}/{len(STORY)} · {beat.on:%a %d %b} · {beat.caption}{OFF}")
    if not args.auto:
        input()
    msg = message(args.worker, beat)
    if args.voice and beat.text and (audio := speak(beat.text, script_language(beat.text) or "Hindi")):
        play(audio)
        msg = Message(worker_id=args.worker, audio=audio, audio_mime="audio/mp4")
    print(f"{BOLD}rider>{OFF} " + (f"[screenshot: {beat.screen}]" if beat.screen else beat.text))
    reply = bot.handle(msg)
    print(f"\n{BOLD}[{reply.agent}]{OFF}\n{reply.text}\n")
    if args.voice and reply.speech and (audio := speak(reply.speech, reply.language)):
        play(audio)

if args.db != ":memory:":
    print(f"{DIM}Rider kept in {args.db}. For their /me page, run the server with DEMO_TODAY={clock.day} "
          f"so its deadlines match.{OFF}")
