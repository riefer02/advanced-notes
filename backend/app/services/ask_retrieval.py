"""Retrieval half of the Ask pipeline: plan, embed, fetch, shape sources.

The route used to own plan parsing, semantic availability, per-domain keyword
search and source shaping — 25 branches of domain logic in a controller
(rule 1). Here it is testable without HTTP and a new source kind is one
function, not a third copy-pasted loop.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass

from .ask_service import RetrievedSource
from .embeddings import vector_to_json, vector_to_pg_literal
from .folder_utils import extract_folder_paths
from .query_planner import AskIntent, QueryPlan
from .resilience import with_fallback

_MEAL_SOURCE_LIMIT = 4
_VINYL_SOURCE_LIMIT = 4
_EXCERPT_CHARS = 2000
_SNIPPET_CHARS = 220


def _iso(value) -> str:  # noqa: ANN001
    return value.isoformat() if hasattr(value, "isoformat") else str(value or "")


@dataclass(frozen=True)
class RetrievalOutcome:
    """Everything the route needs after retrieval."""

    plan: QueryPlan
    sources: list[RetrievedSource]
    semantic_available: bool
    fts_query: str


def _meal_sources(
    storage,  # noqa: ANN001
    user_id: str,
    keywords: list[str],
    start_date: str | None,
    end_date: str | None,
    limit: int = _MEAL_SOURCE_LIMIT,
) -> list[RetrievedSource]:
    """Keyword search over meals, filtered by the plan's date range."""
    seen: dict[str, object] = {}
    for keyword in keywords:
        if not keyword.strip():
            continue
        for meal in storage.search_meals(user_id, keyword, limit=limit):
            if start_date and meal.meal_date < start_date:
                continue
            if end_date and meal.meal_date > end_date:
                continue
            seen[meal.id] = meal
            if len(seen) >= limit:
                break
        if len(seen) >= limit:
            break

    sources: list[RetrievedSource] = []
    for meal in list(seen.values())[:limit]:
        item_names = ", ".join(item.name for item in meal.items)
        content = meal.transcription or item_names
        sources.append(
            RetrievedSource(
                kind="meal",
                source_id=f"meal:{meal.id}",
                title=f"{meal.meal_type.title()} · {meal.meal_date}",
                updated_at=_iso(meal.created_at),
                date=meal.meal_date,
                tags=[],
                snippet=content[:_SNIPPET_CHARS],
                score=0.0,
                content_excerpt=(
                    content + (f"\nItems: {item_names}" if item_names else "")
                )[:_EXCERPT_CHARS],
            )
        )
    return sources


def _vinyl_sources(
    storage,  # noqa: ANN001
    user_id: str,
    keywords: list[str],
    limit: int = _VINYL_SOURCE_LIMIT,
) -> list[RetrievedSource]:
    """Keyword search over the vinyl library."""
    seen: dict[str, object] = {}
    for keyword in keywords:
        if not keyword.strip():
            continue
        for record in storage.list_vinyl_records(user_id, search=keyword, limit=limit):
            seen[record.id] = record
            if len(seen) >= limit:
                break
        if len(seen) >= limit:
            break

    sources: list[RetrievedSource] = []
    for record in list(seen.values())[:limit]:
        excerpt = " · ".join(
            part
            for part in [
                str(record.release_year) if record.release_year else "",
                record.label or "",
                ", ".join(record.genre or []),
            ]
            if part
        )
        sources.append(
            RetrievedSource(
                kind="vinyl",
                source_id=f"vinyl:{record.id}",
                title=f"{record.artist} — {record.album_title}",
                updated_at=_iso(record.created_at),
                tags=list(record.genre or []),
                snippet=excerpt[:_SNIPPET_CHARS],
                score=0.0,
                content_excerpt=excerpt[:_EXCERPT_CHARS],
            )
        )
    return sources


class AskRetrievalService:
    """Plan a question, embed it, retrieve notes and join other source kinds."""

    def __init__(self, storage, planner, embeddings, usage_tracking=None) -> None:  # noqa: ANN001
        self._storage = storage
        self._planner = planner
        self._embeddings = embeddings
        self._usage_tracking = usage_tracking

    def _embedding_literal(self, user_id: str, plan: QueryPlan, endpoint: str) -> str | None:
        """Embed the plan's semantic query; None when embeddings are down."""
        call = with_fallback(
            lambda: self._embeddings.embed_query_with_usage(plan.semantic_query),
            fallback=lambda: None,
            service="embeddings",
        )
        if call is None:
            # Never pass a zero vector to pgvector: cosine distance is undefined
            # for it and produces NaN scores (invalid JSON).
            return None

        if self._usage_tracking is not None:
            with suppress(Exception):
                self._usage_tracking.record_usage(
                    user_id=user_id,
                    service_type="embedding",
                    model=call.model,
                    prompt_tokens=call.usage.prompt_tokens if call.usage else None,
                    total_tokens=call.usage.total_tokens if call.usage else None,
                    latency_ms=call.latency_ms,
                    endpoint=endpoint,
                    count_toward_quota=False,
                )

        if self._storage.dialect == "postgresql":
            return vector_to_pg_literal(call.vector)
        return vector_to_json(call.vector)

    def retrieve(
        self,
        user_id: str,
        query: str,
        max_results: int,
        *,
        endpoint: str = "/api/ask",
    ) -> RetrievalOutcome:
        known_tags = self._storage.get_all_tags(user_id)
        known_folders = extract_folder_paths(self._storage.get_folder_tree(user_id))

        plan = with_fallback(
            lambda: self._planner.plan(
                question=query,
                known_tags=known_tags,
                known_folders=known_folders,
                result_limit=max_results,
            ),
            fallback=lambda: QueryPlan(
                intent=AskIntent.fact_lookup,
                semantic_query=query,
                result_limit=max_results,
            ),
            service="query planner",
        )

        q_literal = self._embedding_literal(user_id, plan, endpoint)
        fts_query = " ".join(plan.keywords).strip() if plan.keywords else plan.semantic_query

        retrieval = self._storage.retrieve_for_question(
            user_id=user_id,
            fts_query=fts_query,
            query_embedding_literal=q_literal,
            folder_paths=plan.folder_paths,
            include_tags=plan.include_tags,
            exclude_tags=plan.exclude_tags,
            start_date=plan.time_range.start_date if plan.time_range else None,
            end_date=plan.time_range.end_date if plan.time_range else None,
            limit=plan.result_limit,
            embedding_model=self._embeddings.model,
        )

        sources: list[RetrievedSource] = [
            RetrievedSource(
                kind="note",
                source_id=f"note:{item['note'].id}",
                title=item["note"].title,
                updated_at=_iso(item["note"].updated_at),
                tags=item["note"].tags,
                snippet=item.get("snippet") or "",
                score=float(item.get("score") or 0.0),
                content_excerpt=(item["note"].content or "")[:_EXCERPT_CHARS],
            )
            for item in retrieval
        ]

        keywords = list(plan.keywords) or ([fts_query] if fts_query else [])
        time_range = plan.time_range
        sources.extend(
            _meal_sources(
                self._storage,
                user_id,
                keywords,
                start_date=time_range.start_date if time_range else None,
                end_date=time_range.end_date if time_range else None,
            )
        )
        sources.extend(_vinyl_sources(self._storage, user_id, keywords))

        return RetrievalOutcome(
            plan=plan,
            sources=sources,
            semantic_available=q_literal is not None,
            fts_query=fts_query,
        )
