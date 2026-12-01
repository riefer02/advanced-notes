"""Tests for the in-process limiters used on hot paths."""

from __future__ import annotations

from app.services.rate_limit import InFlightLimiter, SlidingWindowLimiter


def test_inflight_limiter_caps_concurrency_per_key():
    limiter = InFlightLimiter(2)

    assert limiter.try_acquire("user-a") is True
    assert limiter.try_acquire("user-a") is True
    assert limiter.try_acquire("user-a") is False

    # Other users are unaffected.
    assert limiter.try_acquire("user-b") is True

    limiter.release("user-a")
    assert limiter.try_acquire("user-a") is True


def test_inflight_limiter_release_is_idempotent_when_empty():
    limiter = InFlightLimiter(1)

    limiter.release("never-acquired")
    assert limiter.try_acquire("never-acquired") is True


def test_sliding_window_limiter_resets_after_the_window():
    limiter = SlidingWindowLimiter(limit=1, window_seconds=1)

    assert limiter.allow("ip:1") is True
    assert limiter.allow("ip:1") is False
    limiter.reset()
    assert limiter.allow("ip:1") is True
