"""Unit tests for the per-subject MCP gateway rate limiter."""

from __future__ import annotations

import pytest

from app.mcp_gateway.ratelimit import GlobalRateLimiter, SubjectRateLimiter
from app.mcp_gateway.server import GatewaySettings


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_burst_is_spent_then_refills():
    clock = FakeClock()
    limiter = SubjectRateLimiter(rate=2.0, burst=2, clock=clock)

    assert limiter.allow("alice")
    assert limiter.allow("alice")
    assert not limiter.allow("alice")
    assert limiter.retry_after("alice") >= 1

    clock.advance(0.5)
    assert limiter.allow("alice")
    assert not limiter.allow("alice")

    clock.advance(10.0)
    assert limiter.allow("alice")
    assert limiter.allow("alice")
    assert not limiter.allow("alice")


def test_subjects_do_not_share_budgets():
    clock = FakeClock()
    limiter = SubjectRateLimiter(rate=1.0, burst=1, clock=clock)

    assert limiter.allow("alice")
    assert not limiter.allow("alice")
    assert limiter.allow("bob")
    assert not limiter.allow("bob")


def test_subject_count_is_bounded():
    clock = FakeClock()
    limiter = SubjectRateLimiter(rate=1.0, burst=1, clock=clock, max_subjects=3)

    for index in range(20):
        clock.advance(0.01)
        limiter.allow(f"user-{index}")

    assert len(limiter._buckets) <= 3


def test_global_limiter_burst_then_refills():
    clock = FakeClock()
    limiter = GlobalRateLimiter(rate=2.0, burst=2, clock=clock)

    assert limiter.allow()
    assert limiter.allow()
    assert not limiter.allow()
    assert limiter.retry_after() >= 1

    clock.advance(0.5)
    assert limiter.allow()
    assert not limiter.allow()

    clock.advance(10.0)
    assert limiter.allow()
    assert limiter.allow()
    assert not limiter.allow()


@pytest.mark.parametrize(
    ("rate", "burst", "max_subjects"),
    [(0, 1, 1), (-1, 1, 1), (1, 0, 1), (1, 1, 0)],
)
def test_invalid_settings_raise(rate, burst, max_subjects):
    with pytest.raises(ValueError):
        SubjectRateLimiter(rate, burst, max_subjects=max_subjects)


@pytest.mark.parametrize(("rate", "burst"), [(0, 1), (-1, 1), (1, 0)])
def test_invalid_global_settings_raise(rate, burst):
    with pytest.raises(ValueError):
        GlobalRateLimiter(rate, burst)


def test_gateway_settings_reject_invalid_rates():
    with pytest.raises(ValueError):
        GatewaySettings(
            "https://mcp.example.test/mcp",
            "https://clerk.example.test",
            "https://chisos.example.test",
            requests_per_second=0,
        )
    with pytest.raises(ValueError):
        GatewaySettings(
            "https://mcp.example.test/mcp",
            "https://clerk.example.test",
            "https://chisos.example.test",
            requests_per_burst=0,
        )
    with pytest.raises(ValueError):
        GatewaySettings(
            "https://mcp.example.test/mcp",
            "https://clerk.example.test",
            "https://chisos.example.test",
            global_requests_per_second=0,
        )
    with pytest.raises(ValueError):
        GatewaySettings(
            "https://mcp.example.test/mcp",
            "https://clerk.example.test",
            "https://chisos.example.test",
            global_requests_per_burst=0,
        )
