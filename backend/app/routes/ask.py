import json as _json
from contextlib import suppress

from flask import Blueprint, g, jsonify

from ..auth import require_auth
from ..services.ask_service import RetrievedSource, extract_inline_citation_ids
from ..services.container import get_services
from ..services.embeddings import vector_to_json, vector_to_pg_literal
from ..services.folder_utils import extract_folder_paths
from ..services.query_planner import AskIntent, QueryPlan
from ..services.resilience import require_external, with_fallback
from ._helpers import (
    _maybe_send_cost_alert,
    api_error,
    api_error_from_exception,
    json_object,
    parse_pagination,
    require_quota,
)

bp = Blueprint("ask", __name__)


def _iso(value) -> str:  # noqa: ANN001
    return value.isoformat() if hasattr(value, "isoformat") else str(value or "")


def _meal_sources(
    svc,  # noqa: ANN001
    user_id: str,
    keywords: list[str],
    start_date: str | None,
    end_date: str | None,
    limit: int = 4,
) -> list[RetrievedSource]:
    """Keyword search over meals, filtered by the plan's date range."""
    seen: dict[str, object] = {}
    for keyword in keywords:
        if not keyword.strip():
            continue
        for meal in svc.storage.search_meals(user_id, keyword, limit=limit):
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
        title = f"{meal.meal_type.title()} · {meal.meal_date}"
        sources.append(
            RetrievedSource(
                kind="meal",
                source_id=f"meal:{meal.id}",
                title=title,
                updated_at=_iso(meal.created_at),
                date=meal.meal_date,
                tags=[],
                snippet=content[:220],
                score=0.0,
                content_excerpt=(content + (f"\nItems: {item_names}" if item_names else ""))[:2000],
            )
        )
    return sources


def _vinyl_sources(
    svc,  # noqa: ANN001
    user_id: str,
    keywords: list[str],
    limit: int = 4,
) -> list[RetrievedSource]:
    """Keyword search over the vinyl library."""
    seen: dict[str, object] = {}
    for keyword in keywords:
        if not keyword.strip():
            continue
        for record in svc.storage.list_vinyl_records(user_id, search=keyword, limit=limit):
            seen[record.id] = record
            if len(seen) >= limit:
                break
        if len(seen) >= limit:
            break

    sources: list[RetrievedSource] = []
    for record in list(seen.values())[:limit]:
        title = f"{record.artist} — {record.album_title}"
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
                title=title,
                updated_at=_iso(record.created_at),
                tags=list(record.genre or []),
                snippet=excerpt[:220],
                score=0.0,
                content_excerpt=excerpt[:2000],
            )
        )
    return sources


@bp.post("/ask")
@require_auth
@require_quota("ai_calls", reserve_as="chat")
def ask_notes():
    """Ask a natural-language question about your notes."""
    user_id = g.user_id
    svc = get_services()
    data = json_object(required=False)

    query = (data.get("query") or "").strip()
    if not query:
        return api_error("Body field 'query' is required", 400)

    max_results = int(data.get("max_results", 12) or 12)
    max_results = max(1, min(max_results, 50))
    debug = bool(data.get("debug", False))

    try:
        known_tags = svc.storage.get_all_tags(user_id)
        folder_tree = svc.storage.get_folder_tree(user_id)

        known_folders = extract_folder_paths(folder_tree)

        plan = with_fallback(
            lambda: svc.planner.plan(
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

        # If embeddings are down, skip semantic search and rank keyword hits
        # only. Never pass a zero vector to pgvector: cosine distance is
        # undefined for it and can produce NaN scores (invalid JSON).
        q_call = with_fallback(
            lambda: svc.embeddings.embed_query_with_usage(plan.semantic_query),
            fallback=lambda: None,
            service="embeddings",
        )
        q_vec = q_call.vector if q_call is not None else None
        if q_call is not None:
            with suppress(Exception):
                svc.usage_tracking.record_usage(
                    user_id=user_id,
                    service_type="embedding",
                    model=q_call.model,
                    prompt_tokens=q_call.usage.prompt_tokens if q_call.usage else None,
                    total_tokens=q_call.usage.total_tokens if q_call.usage else None,
                    latency_ms=q_call.latency_ms,
                    endpoint="/api/ask",
                    count_toward_quota=False,
                )
        q_literal = None
        if q_vec is not None:
            q_literal = (
                vector_to_pg_literal(q_vec)
                if svc.storage.dialect == "postgresql"
                else vector_to_json(q_vec)
            )

        fts_query = " ".join(plan.keywords).strip() if plan.keywords else plan.semantic_query

        retrieval = svc.storage.retrieve_for_question(
            user_id=user_id,
            fts_query=fts_query,
            query_embedding_literal=q_literal,
            folder_paths=plan.folder_paths,
            include_tags=plan.include_tags,
            exclude_tags=plan.exclude_tags,
            start_date=plan.time_range.start_date if plan.time_range else None,
            end_date=plan.time_range.end_date if plan.time_range else None,
            limit=plan.result_limit,
            embedding_model=svc.embeddings.model,
        )

        retrieved_sources: list[RetrievedSource] = []
        for item in retrieval:
            note = item["note"]
            excerpt = (note.content or "")[:2000]
            retrieved_sources.append(
                RetrievedSource(
                    kind="note",
                    source_id=f"note:{note.id}",
                    title=note.title,
                    updated_at=_iso(note.updated_at),
                    tags=note.tags,
                    snippet=item.get("snippet") or "",
                    score=float(item.get("score") or 0.0),
                    content_excerpt=excerpt,
                )
            )

        keywords = list(plan.keywords)
        if not keywords and fts_query:
            keywords = [fts_query]
        time_range = plan.time_range
        retrieved_sources.extend(
            _meal_sources(
                svc,
                user_id,
                keywords,
                start_date=time_range.start_date if time_range else None,
                end_date=time_range.end_date if time_range else None,
            )
        )
        retrieved_sources.extend(_vinyl_sources(svc, user_id, keywords))

        warnings: list[str] = []
        if q_literal is None:
            warnings.append("Semantic search is unavailable; showing keyword matches.")
        if not retrieved_sources:
            warnings.append("No matching notes, meals, or records found for this question.")

        ask_result = require_external(
            lambda: svc.asker.answer(query, plan, retrieved_sources, return_usage=True),
            service="ask service",
        )
        answer = ask_result.answer

        if ask_result.usage:
            svc.usage_tracking.record_usage(
                user_id=user_id,
                service_type="chat",
                model=ask_result.model,
                prompt_tokens=ask_result.usage.prompt_tokens,
                completion_tokens=ask_result.usage.completion_tokens,
                total_tokens=ask_result.usage.total_tokens,
                latency_ms=ask_result.latency_ms,
                endpoint="/api/ask",
                count_toward_quota=False,
            )
            _maybe_send_cost_alert(svc)

        cited_source_ids = getattr(answer, "cited_source_ids", []) or answer.cited_note_ids
        cited_source_ids = [
            source_id if ":" in source_id else f"note:{source_id}" for source_id in cited_source_ids
        ]
        # Some answers only carry inline markers; keep the history citation list
        # complete by folding in IDs that reference a source we actually retrieved.
        known_source_ids = {source.source_id for source in retrieved_sources}
        inline_source_ids = [
            source_id
            for source_id in extract_inline_citation_ids(answer.answer_markdown)
            if source_id in known_source_ids
        ]
        cited_source_ids = list(dict.fromkeys([*cited_source_ids, *inline_source_ids]))
        source_scores = {source.source_id: source.score for source in retrieved_sources}
        ask_id = svc.storage.save_ask_history(
            user_id=user_id,
            query=query,
            query_plan_json=plan.model_dump_json(),
            answer_markdown=answer.answer_markdown,
            cited_note_ids_json=_json.dumps(cited_source_ids),
            source_scores_json=_json.dumps(source_scores),
        )

        sources = [
            {
                "kind": source.kind,
                "source_id": source.source_id,
                "note_id": (
                    source.source_id.removeprefix("note:") if source.kind == "note" else None
                ),
                "title": source.title,
                "updated_at": source.updated_at,
                "date": source.date,
                "tags": source.tags,
                "snippet": source.snippet,
                "score": source.score,
            }
            for source in retrieved_sources
        ]

        response = {
            "answer_markdown": answer.answer_markdown,
            "query_plan": plan.model_dump(),
            "sources": sources,
            "warnings": warnings,
            "followups": answer.followups,
            "ask_id": ask_id,
        }
        if debug:
            response["debug"] = {
                "fts_query": fts_query,
                "embedding_model": svc.embeddings.model,
            }
        return jsonify(response)
    except Exception as e:
        return api_error_from_exception(e)


# ============================================================================
# DIGEST HISTORY
# ============================================================================


@bp.get("/digests")
@require_auth
def list_digests():
    user_id = g.user_id
    svc = get_services()
    try:
        limit, offset = parse_pagination(default_limit=50, max_limit=100)
        digests = svc.storage.list_digests(user_id, limit=limit, offset=offset)
        return jsonify(
            {
                "digests": [d.model_dump() for d in digests],
                "total": svc.storage.count_digests(user_id),
                "limit": limit,
                "offset": offset,
            }
        )
    except Exception as e:
        return api_error_from_exception(e)


@bp.get("/digests/<digest_id>")
@require_auth
def get_digest(digest_id: str):
    user_id = g.user_id
    svc = get_services()
    try:
        digest = svc.storage.get_digest(user_id, digest_id)
        if not digest:
            return api_error("Digest not found", 404)
        return jsonify(digest.model_dump())
    except Exception as e:
        return api_error_from_exception(e)


@bp.delete("/digests/<digest_id>")
@require_auth
def delete_digest(digest_id: str):
    user_id = g.user_id
    svc = get_services()
    try:
        success = svc.storage.delete_digest(user_id, digest_id)
        if not success:
            return api_error("Digest not found", 404)
        return jsonify({"success": True})
    except Exception as e:
        return api_error_from_exception(e)


# ============================================================================
# ASK HISTORY
# ============================================================================


def _parse_cited_note_ids(raw: str | None) -> list[str]:
    """Return the cited note IDs from stored JSON, ignoring malformed rows."""
    try:
        parsed = _json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [note_id for note_id in parsed if isinstance(note_id, str) and note_id]


def _serialize_ask_history(svc, user_id: str, items: list) -> list[dict]:
    """Add human-readable cited note titles to ask history payloads.

    The stored JSON only keeps IDs, so the UI showed "Note a1b2c3d4". Resolve
    all cited IDs in one storage call; a missing note (deleted or invisible)
    keeps ``title=None`` and the client falls back to the short ID.
    """
    cited_ids_by_item = {item.id: _parse_cited_note_ids(item.cited_note_ids_json) for item in items}
    unique_ids = list(
        dict.fromkeys(note_id for ids in cited_ids_by_item.values() for note_id in ids)
    )

    titles: dict[str, str] = {}
    if unique_ids:
        for note in svc.storage.get_notes_by_ids(user_id, unique_ids):
            titles[note.id] = note.title

    payloads: list[dict] = []
    for item in items:
        payload = item.model_dump()
        payload["cited_notes"] = [
            {"id": note_id, "title": titles.get(note_id)} for note_id in cited_ids_by_item[item.id]
        ]
        payloads.append(payload)
    return payloads


@bp.get("/ask-history")
@require_auth
def list_ask_history():
    user_id = g.user_id
    svc = get_services()
    try:
        limit, offset = parse_pagination(default_limit=50, max_limit=100)
        items = svc.storage.list_ask_history(user_id, limit=limit, offset=offset)
        return jsonify(
            {
                "items": _serialize_ask_history(svc, user_id, items),
                "total": svc.storage.count_ask_history(user_id),
                "limit": limit,
                "offset": offset,
            }
        )
    except Exception as e:
        return api_error_from_exception(e)


@bp.get("/ask-history/<ask_id>")
@require_auth
def get_ask_history(ask_id: str):
    user_id = g.user_id
    svc = get_services()
    try:
        item = svc.storage.get_ask_history(user_id, ask_id)
        if not item:
            return api_error("Ask history item not found", 404)
        return jsonify(_serialize_ask_history(svc, user_id, [item])[0])
    except Exception as e:
        return api_error_from_exception(e)


@bp.delete("/ask-history/<ask_id>")
@require_auth
def delete_ask_history(ask_id: str):
    user_id = g.user_id
    svc = get_services()
    try:
        success = svc.storage.delete_ask_history(user_id, ask_id)
        if not success:
            return api_error("Ask history item not found", 404)
        return jsonify({"success": True})
    except Exception as e:
        return api_error_from_exception(e)
