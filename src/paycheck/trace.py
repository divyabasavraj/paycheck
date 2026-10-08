"""What the agents are doing, step by step, for the dashboard's live view (Day 19).

Every message the Orchestrator handles is one "run". Each agent that touches it adds a step:
what it decided and the numbers it decided on ("intent: confirm", "3 findings, ₹180 owed",
"model reply rejected: ₹95 isn't in the audit, sent the template"). The live view shows them as
they happen, so a demo audience can see that the arithmetic is code and the model only writes.

Steps live in memory, the last MAX_STEPS of them; nothing here is a record anyone relies on.
They never carry a worker's id or phone number: the run shows a short tag, hashed with a salt
that changes on every restart, so it can't be looked up from a phone number. A worker's own
words can still hold one ("call me on 98765 43210"), so every step's text and data go through
redact.py first (Day 21).
Messages are handled in worker threads (the WhatsApp webhook) and read by an async stream, so
the buffer is guarded by a lock and readers poll for steps newer than the last one they saw.
"""

import hashlib
import secrets
import threading
from collections import deque
from contextvars import ContextVar
from datetime import UTC, datetime
from itertools import count

from pydantic import BaseModel, Field

from paycheck.redact import redact, redact_value

MAX_STEPS = 500


class Step(BaseModel):
    id: int
    at: datetime
    run: int  # one message from one worker
    rider: str  # short pseudonym, never the id
    agent: str
    text: str
    data: dict = Field(default_factory=dict)


class Tracer:
    def __init__(self, size: int = MAX_STEPS):
        self._steps: deque[Step] = deque(maxlen=size)
        self._lock = threading.Lock()
        self._ids = count(1)
        self._runs = count(1)
        self._salt = secrets.token_hex(8)
        self._current: ContextVar[tuple[int, str] | None] = ContextVar("run", default=None)

    def start(self, worker_id: str):
        """Begin a run for one message. Returns a token for `end`."""
        rider = hashlib.sha256(f"{self._salt}:{worker_id}".encode()).hexdigest()[:6]
        return self._current.set((next(self._runs), rider))

    def end(self, token) -> None:
        self._current.reset(token)

    def step(self, agent: str, text: str, **data) -> None:
        run = self._current.get()
        if run is None:  # an agent called outside a message (a script, a test): nothing to show
            return
        with self._lock:
            self._steps.append(Step(id=next(self._ids), at=datetime.now(UTC), run=run[0], rider=run[1],
                                    agent=agent, text=redact(text), data=redact_value(data)))

    def since(self, after: int = 0) -> list[Step]:
        with self._lock:
            return [s for s in self._steps if s.id > after]


tracer = Tracer()
step = tracer.step
