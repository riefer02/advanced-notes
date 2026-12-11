"""Per-account request budgets for the public MCP gateway.

The hosted pilot sits behind one process-wide pre-authentication budget so an
anonymous flood cannot exhaust the process. That shared budget alone lets one
authenticated account starve the others. This limiter adds a token bucket per
verified subject after authentication, so widening enrollment keeps every
account's fair share independent.

The gateway runs one event loop per instance, so the limiter is deliberately
in-memory and lock-free. Budgets do not survive a restart or span replicas; an
edge provider still owns distributed limits. Bucket count is bounded so a
credential spray cannot grow memory without limit.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class _Bucket:
    tokens: float
    updated_at: float


class SubjectRateLimiter:
    """A monotonic token bucket per subject, bounded to ``max_subjects``."""
    def __init__(
        self,
        rate: float,
        burst: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_subjects: int = 4096,
    ) -> None:
        if rate <= 0:
            raise ValueError("The MCP request rate must be positive.")
        if burst < 1:
            raise ValueError("The MCP request burst must be at least one.")
        if max_subjects < 1:
            raise ValueError("The MCP subject budget must be at least one.")
        self._rate = float(rate)
        self._burst = float(burst)
        self._clock = clock
        self._max_subjects = max_subjects
        self._buckets: dict[str, _Bucket] = {}

    def allow(self, subject: str) -> bool:
        """Spend one request from the subject's bucket."""
        now = self._clock()
        bucket = self._buckets.get(subject)
        if bucket is None:
            if len(self._buckets) >= self._max_subjects:
                self._evict()
            bucket = _Bucket(tokens=self._burst, updated_at=now)
            self._buckets[subject] = bucket
        else:
            elapsed = max(0.0, now - bucket.updated_at)
            bucket.tokens = min(self._burst, bucket.tokens + elapsed * self._rate)
            bucket.updated_at = now

        if bucket.tokens < 1.0:
            return False
        bucket.tokens -= 1.0
        return True

    def retry_after(self, subject: str) -> int:
        """Whole seconds a client should wait before the next request succeeds."""
        bucket = self._buckets.get(subject)
        if bucket is None:
            return 1
        missing = max(0.0, 1.0 - bucket.tokens)
        return max(1, int(missing / self._rate) + 1)

    def _evict(self) -> None:
        """Drop refilled buckets first, then the least recently seen subject."""
        idle = [key for key, bucket in self._buckets.items() if bucket.tokens >= self._burst]
        for key in idle:
            del self._buckets[key]
        while len(self._buckets) >= self._max_subjects:
            oldest = min(self._buckets, key=lambda key: self._buckets[key].updated_at)
            del self._buckets[oldest]


class GlobalRateLimiter:
    """One process-wide budget, applied before authentication.

    Every deployment needs this, not only the pilot wrapper: unauthenticated
    traffic never reaches a subject bucket. It bounds work per process; a
    distributed limit still belongs at the edge.
    """

    def __init__(
        self,
        rate: float,
        burst: int,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if rate <= 0:
            raise ValueError("The MCP global rate must be positive.")
        if burst < 1:
            raise ValueError("The MCP global burst must be at least one.")
        self._rate = float(rate)
        self._burst = float(burst)
        self._clock = clock
        self._tokens = float(burst)
        self._updated_at = clock()

    def allow(self) -> bool:
        """Spend one request from the shared bucket."""
        now = self._clock()
        self._tokens = min(
            self._burst, self._tokens + max(0.0, now - self._updated_at) * self._rate
        )
        self._updated_at = now
        if self._tokens < 1.0:
            return False
        self._tokens -= 1.0
        return True

    def retry_after(self) -> int:
        """Whole seconds a client should wait before the next request succeeds."""
        missing = max(0.0, 1.0 - self._tokens)
        return max(1, int(missing / self._rate) + 1)
