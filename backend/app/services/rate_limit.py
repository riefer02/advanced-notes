"""Small in-process sliding-window rate limiter.

Good enough for a single-instance app and for protecting a public
"report a problem" endpoint. Limits are per process, so with N workers the
effective allowance is N × limit.
"""

from __future__ import annotations

import threading
import time
from collections import deque


class InFlightLimiter:
    """Bound concurrent requests per key within one process.

    Monthly quota is a read-then-act check, so parallel requests can all pass
    before any counter moves. This caps how far a single user can overshoot;
    with N workers the effective limit is N x ``limit``.
    """

    def __init__(self, limit: int):
        self.limit = max(1, int(limit))
        self._active: dict[str, int] = {}
        self._lock = threading.Lock()

    def try_acquire(self, key: str) -> bool:
        with self._lock:
            active = self._active.get(key, 0)
            if active >= self.limit:
                return False
            self._active[key] = active + 1
            return True

    def release(self, key: str) -> None:
        with self._lock:
            active = self._active.get(key, 0) - 1
            if active <= 0:
                self._active.pop(key, None)
            else:
                self._active[key] = active


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = max(1, limit)
        self.window_seconds = max(1, window_seconds)
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > self.window_seconds:
                hits.popleft()

            if len(hits) >= self.limit:
                return False

            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
