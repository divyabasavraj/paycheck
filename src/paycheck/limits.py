"""Rate limits (Day 21): so one phone, or one script hitting the API, can't use up the free
model quota or the server for everyone else.

A sliding window per key: `allow("919876543210")` says whether one more event fits in the last
`per` seconds. In memory, which is right for one server process: a restart forgets the counts,
which costs nothing worse than a fresh minute. Several processes would need a shared store (Redis).

What is limited, and why these numbers (a busy rider sends a few screenshots an hour):
- every message from a worker: 20 a minute, 300 a day. More is a stuck phone or a script.
- screenshots: 60 a day. Each is two vision-model calls (~30 s, the scarce free-tier quota).
- voice notes: 100 a day. Each is a Whisper call.
- the dashboard and shift-logger API: 120 requests a minute per address.
- wrong link tokens: 10 a minute per address. A token is 32 random bytes, so guessing one is
  already hopeless; this keeps the attempts out of the logs and the database.
"""

import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    def __init__(self, limit: int, per: float, clock: Callable[[], float] = time.monotonic, max_keys: int = 100_000):
        self.limit, self.per, self.clock, self.max_keys = limit, per, clock, max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Count one event for `key` if it fits; False (and nothing counted) if it doesn't."""
        now = self.clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.per:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            if len(self._hits) > self.max_keys:
                self._forget(now)
            return True

    def full(self, key: str) -> bool:
        """Would the next event be refused? Counts nothing."""
        now = self.clock()
        with self._lock:
            hits = self._hits.get(key, ())
            return sum(t > now - self.per for t in hits) >= self.limit

    def _forget(self, now: float) -> None:
        """Drop keys with nothing in the window, so a flood of new keys can't grow memory forever."""
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= now - self.per]:
            del self._hits[key]


class Limits:
    """Everything one worker's messages are counted against. `check` returns None when the
    message may go ahead, or the reason it may not."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.minute = RateLimiter(20, 60, clock)
        self.day = RateLimiter(300, 86_400, clock)
        self.by_kind = {"image": RateLimiter(60, 86_400, clock), "audio": RateLimiter(100, 86_400, clock)}
        self.told = RateLimiter(1, 600, clock)  # tell a worker they're limited at most once per 10 minutes

    def check(self, worker: str, kind: str) -> str | None:
        if not self.minute.allow(worker):
            return "minute"
        if not self.day.allow(worker):
            return "day"
        if kind in self.by_kind and not self.by_kind[kind].allow(worker):
            return kind
        return None

    def should_tell(self, worker: str) -> bool:
        return self.told.allow(worker)
