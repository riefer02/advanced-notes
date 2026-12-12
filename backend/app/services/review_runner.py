"""Period window and orchestration for a cited review.

The route validates the request, this service decides what the window means,
retrieves both periods, and calls the reviewer. Keeping the window math here
means the controller stays thin and the boundary rules are unit-testable.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from ..lib.clock import utc_today
from .ask_retrieval import AskRetrievalService
from .ask_service import RetrievedSource
from .openai_provider import TokenUsage
from .review_service import ReviewGeneration, ReviewResult, ReviewService, empty_review

REVIEW_PERIODS = {"week": 7, "month": 30}


@dataclass(frozen=True)
class ReviewWindow:
    period: str
    start_day: date
    end_day: date
    start: datetime
    end: datetime
    previous_start: datetime
    previous_end: datetime


@dataclass(frozen=True)
class ReviewOutcome:
    window: ReviewWindow
    review: ReviewResult
    sources: list[RetrievedSource]
    usage: TokenUsage | None = None
    model: str = ""
    latency_ms: float | None = None
    empty: bool = False


def build_review_window(period: str, end_date: str | None = None) -> ReviewWindow:
    """Resolve a period name and optional end date into an inclusive window."""
    normalized = (period or "week").strip().lower()
    if normalized not in REVIEW_PERIODS:
        raise ValueError("Body field 'period' must be 'week' or 'month'")

    try:
        end_day = date.fromisoformat(end_date) if end_date else utc_today()
    except ValueError as exc:
        raise ValueError("Body field 'end_date' must be an ISO date") from exc

    days = REVIEW_PERIODS[normalized]
    start_day = end_day - timedelta(days=days - 1)
    start = datetime.combine(start_day, time.min)
    end = datetime.combine(end_day, time.max)
    previous_start = datetime.combine(start_day - timedelta(days=days), time.min)
    previous_end = start - timedelta(microseconds=1)
    return ReviewWindow(
        period=normalized,
        start_day=start_day,
        end_day=end_day,
        start=start,
        end=end,
        previous_start=previous_start,
        previous_end=previous_end,
    )


class ReviewRunner:
    """Retrieve both periods and ask the reviewer for one cited reflection."""

    def __init__(
        self,
        *,
        retrieval: AskRetrievalService,
        reviewer: ReviewService,
    ) -> None:
        self._retrieval = retrieval
        self._reviewer = reviewer

    def run(self, user_id: str, window: ReviewWindow) -> ReviewOutcome:
        sources = self._retrieval.retrieve_for_period(
            user_id, window.start, window.end
        )
        if not sources:
            return ReviewOutcome(
                window=window,
                review=empty_review(window.start, window.end),
                sources=[],
                empty=True,
            )

        previous_sources = self._retrieval.retrieve_for_period(
            user_id, window.previous_start, window.previous_end
        )
        generated = self._reviewer.generate(
            start=window.start,
            end=window.end,
            sources=sources,
            previous_sources=previous_sources,
            return_usage=True,
        )
        if isinstance(generated, ReviewGeneration):
            return ReviewOutcome(
                window=window,
                review=generated.review,
                sources=sources,
                usage=generated.usage,
                model=generated.model,
                latency_ms=generated.latency_ms,
            )
        return ReviewOutcome(window=window, review=generated, sources=sources)
