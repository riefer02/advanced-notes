"""Generate a cited, period-based review of a person's captured life.

A review is the same retrieval problem as Ask with a different output contract:
a time window, a comparison to the previous window, and every claim tied to a
source. It deliberately reuses ``RetrievedSource`` and the shared source block
format so notes, meals, and records read the same way to the model.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field, field_validator

from . import prompts
from .ask_service import (
    INLINE_CITATION_PATTERN,
    RetrievedSource,
    extract_inline_citation_ids,
    format_source_blocks,
)
from .openai_provider import TokenUsage, build_openai_client, chat_json, chat_model

logger = logging.getLogger(__name__)

_PREVIOUS_EXCERPT_CHARS = 240
_PREVIOUS_SOURCE_LIMIT = 25


class ReviewResult(BaseModel):
    """The review a person reads, plus the citations that support it."""

    headline: str = Field(description="One sentence that captures the period.")
    summary: str = Field(description="Short markdown review of what actually happened.")
    themes: list[str] = Field(
        default_factory=list,
        description="Two to five themes that recur in the period, each cited.",
    )
    changes: list[str] = Field(
        default_factory=list,
        description="What changed compared with the previous period, each cited.",
    )
    open_loops: list[str] = Field(
        default_factory=list,
        description="Explicit commitments or unresolved questions from the period.",
    )
    suggestions: list[str] = Field(
        default_factory=list,
        description="At most three optional, evidence-backed next steps.",
    )
    cited_source_ids: list[str] = Field(
        default_factory=list,
        description="Every SOURCE_ID used in the review.",
    )

    @field_validator("headline")
    @classmethod
    def _cap_headline(cls, value: str) -> str:
        return value[:200]

    @field_validator("summary")
    @classmethod
    def _cap_summary(cls, value: str) -> str:
        return value[:8000]

    @field_validator("themes", "changes", "open_loops")
    @classmethod
    def _cap_five(cls, value: list[str]) -> list[str]:
        return value[:5]

    @field_validator("suggestions")
    @classmethod
    def _cap_three(cls, value: list[str]) -> list[str]:
        return value[:3]

    @field_validator("cited_source_ids")
    @classmethod
    def _cap_citations(cls, value: list[str]) -> list[str]:
        return value[:50]


def sanitize_review(review: ReviewResult, sources: list[RetrievedSource]) -> ReviewResult:
    """Remove citations the review did not actually retrieve.

    The model can invent an ID or cite a previous-period source. Dead chips are
    worse than no chip, so unknown markers are dropped and the cited list is
    rebuilt from the markers that survive.
    """
    allowed = {source.source_id.lower(): source.source_id for source in sources}

    def clean(text: str) -> str:
        def replace(match: re.Match[str]) -> str:
            source_id = match.group("cjk") or match.group("double") or match.group("single")
            if source_id and source_id.lower() in allowed:
                return match.group(0)
            return ""

        return INLINE_CITATION_PATTERN.sub(replace, text or "").strip()

    def plain(text: str) -> str:
        """A title is plain text; citation markers belong in the body."""
        stripped = INLINE_CITATION_PATTERN.sub("", text or "")
        return re.sub(r"\s+([.,!?;:])", r"\1", stripped).strip()

    def clean_list(items: list[str]) -> list[str]:
        return [cleaned for item in items if (cleaned := clean(item))]

    headline = plain(review.headline)
    summary = clean(review.summary)
    themes = clean_list(review.themes)
    changes = clean_list(review.changes)
    open_loops = clean_list(review.open_loops)
    suggestions = clean_list(review.suggestions)

    cited: list[str] = []
    for source_id in review.cited_source_ids:
        canonical = allowed.get(source_id.lower())
        if canonical and canonical not in cited:
            cited.append(canonical)

    for text in [headline, summary, *themes, *changes, *open_loops, *suggestions]:
        for source_id in extract_inline_citation_ids(text):
            canonical = allowed.get(source_id.lower())
            if canonical and canonical not in cited:
                cited.append(canonical)

    return review.model_copy(
        update={
            "headline": headline,
            "summary": summary,
            "themes": themes,
            "changes": changes,
            "open_loops": open_loops,
            "suggestions": suggestions,
            "cited_source_ids": cited,
        }
    )


class ReviewGeneration(BaseModel):
    """Review plus the provider usage the route records."""

    review: ReviewResult
    usage: TokenUsage | None = None
    model: str = ""
    latency_ms: float | None = None


def empty_review(start: datetime, end: datetime) -> ReviewResult:
    period = f"{start.date().isoformat()} to {end.date().isoformat()}"
    return ReviewResult(
        headline="Nothing captured in this period yet.",
        summary=(
            f"There are no notes, meals, or records from {period}. "
            "Capture a thought first, then ask for a review."
        ),
        themes=[],
        changes=[],
        open_loops=[],
        suggestions=[],
        cited_source_ids=[],
    )


class ReviewService:
    """Turn a window of captured sources into a cited reflection."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        client: OpenAI | None = None,
    ):
        self.client = client or build_openai_client(api_key)
        self.model = model or chat_model()

    def generate(
        self,
        *,
        start: datetime,
        end: datetime,
        sources: list[RetrievedSource],
        previous_sources: list[RetrievedSource] | None = None,
        return_usage: bool = False,
    ) -> ReviewResult | ReviewGeneration:
        if not sources:
            empty = empty_review(start, end)
            if return_usage:
                return ReviewGeneration(review=empty, usage=None, model=self.model)
            return empty

        prompt = self._build_prompt(
            start=start,
            end=end,
            sources=sources,
            previous_sources=previous_sources or [],
        )

        try:
            completion = chat_json(
                ReviewResult,
                client=self.client,
                model=self.model,
                prompt_id=prompts.REVIEW_SYSTEM,
                user=prompt,
                temperature=0.3,
            )
        except OpenAIError as exc:
            logger.warning("OpenAI API error during review: %s", exc)
            raise

        if return_usage:
            return ReviewGeneration(
                review=sanitize_review(completion.parsed, sources),
                usage=completion.usage,
                model=completion.model,
                latency_ms=completion.latency_ms,
            )
        return sanitize_review(completion.parsed, sources)

    def _build_prompt(
        self,
        *,
        start: datetime,
        end: datetime,
        sources: list[RetrievedSource],
        previous_sources: list[RetrievedSource],
    ) -> str:
        current = format_source_blocks(sources)
        previous = self._compact_previous(previous_sources)

        return f"""REVIEW PERIOD: {start.date().isoformat()} to {end.date().isoformat()}

CURRENT PERIOD SOURCES:
\"\"\"
{current}
\"\"\"

PREVIOUS PERIOD SOURCES (for comparison only; may be empty):
\"\"\"
{previous}
\"\"\"

TASK:
1) Write a short review of what actually happened in this period. Lead with the concrete events, not a summary of the fact that there are notes.
2) Name 2-5 themes that genuinely recur. If there is not enough evidence for a theme, omit it.
3) Say what changed compared with the previous period. If the previous period is empty, say this is the first review and skip the comparison. Use the previous period only for comparison; do not cite its sources.
4) List open loops only when the person explicitly committed to something or left a question unresolved.
5) Offer at most 3 optional suggestions. They must follow from the sources; phrase them as possibilities, not orders. If nothing is warranted, return an empty list.
6) Cite every factual claim inline with an exact SOURCE_ID marker: [[note:<id>]], [[meal:<id>]], or [[vinyl:<id>]]. Every theme and change should carry at least one citation.
7) Do not add a separate "Sources" section; the app renders the source list itself.
8) Do not invent events, health claims, or advice. If the period is thin, say so plainly.
"""

    @staticmethod
    def _compact_previous(sources: list[RetrievedSource]) -> str:
        if not sources:
            return "(no sources)"
        blocks = []
        for source in sources[:_PREVIOUS_SOURCE_LIMIT]:
            excerpt = (source.snippet or source.content_excerpt)[:_PREVIOUS_EXCERPT_CHARS]
            blocks.append(
                "\n".join(
                    [
                        f"KIND: {source.kind}",
                        f"TITLE: {source.title}",
                        f"DATE: {source.date or source.updated_at}",
                        f"EXCERPT: {excerpt}",
                    ]
                )
            )
        return "\n\n---\n\n".join(blocks)
