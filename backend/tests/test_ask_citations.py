from __future__ import annotations

from typing import Any, cast

from app.services.ask_service import (
    AskService,
    RetrievedSource,
    extract_inline_citation_ids,
)
from app.services.query_planner import AskIntent, QueryPlan

NOTE_ID = "11111111-1111-1111-1111-111111111111"
OTHER_NOTE_ID = "22222222-2222-2222-2222-222222222222"


def test_extracts_every_supported_marker_style() -> None:
    markdown = (
        f"She is Asta.【note:{NOTE_ID}】 "
        f"He is a friend [[note:{OTHER_NOTE_ID}]]. "
        "Lunch [meal:42] and a record 【vinyl:7】."
    )
    assert extract_inline_citation_ids(markdown) == [
        f"note:{NOTE_ID}",
        f"note:{OTHER_NOTE_ID}",
        "meal:42",
        "vinyl:7",
    ]


def test_ignores_duplicates_and_unknown_kinds() -> None:
    markdown = f"A.【note:{NOTE_ID}】 B.【note:{NOTE_ID}】 C.【slack:9】"
    assert extract_inline_citation_ids(markdown) == [f"note:{NOTE_ID}"]


def test_returns_empty_without_markers() -> None:
    assert extract_inline_citation_ids("") == []
    assert extract_inline_citation_ids("No citations here.") == []


def test_prompt_requests_inline_markers_not_a_sources_section() -> None:
    service = AskService(client=cast(Any, object()))
    prompt = service._build_prompt(  # noqa: SLF001 - prompt contract test
        question="Who do I love?",
        plan=QueryPlan(intent=AskIntent.fact_lookup, semantic_query="love", result_limit=12),
        sources=[
            RetrievedSource(
                kind="note",
                source_id=f"note:{NOTE_ID}",
                title="Girlfriend",
                updated_at="2026-11-30T10:00:00",
                tags=["personal"],
                snippet="Asta is my girlfriend.",
                score=0.9,
                content_excerpt="Asta is my girlfriend.",
            )
        ],
    )

    assert "[[note:<id>]]" in prompt
    assert "Do not add a separate" in prompt
    assert 'include a short "Sources" section' not in prompt
