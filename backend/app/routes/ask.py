import json as _json
from datetime import date, datetime, time, timedelta

from flask import Blueprint, g, jsonify

from ..auth import require_auth
from ..lib.clock import utc_today
from ..services.ask_retrieval import AskRetrievalService
from ..services.ask_service import extract_inline_citation_ids
from ..services.container import get_services
from ..services.resilience import require_external
from ..services.review_service import ReviewService, empty_review
from ._helpers import (
    _maybe_send_cost_alert,
    api_error,
    api_error_from_exception,
    json_object,
    parse_pagination,
    require_quota,
)

bp = Blueprint("ask", __name__)

_SOURCE_PAYLOAD_EXCLUDE = {"content_excerpt"}


def _source_payload(source) -> dict:  # noqa: ANN001
    """Public source shape: enough to render a citation, not the note body."""
    return source.model_dump(exclude=_SOURCE_PAYLOAD_EXCLUDE)



@bp.post("/ask")
@require_auth
@require_quota("ai_calls", reserve_as="chat")
def ask_notes():
    """Ask a natural-language question about your notes, meals, and records."""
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
        outcome = AskRetrievalService(
            storage=svc.storage,
            planner=svc.planner,
            embeddings=svc.embeddings,
            usage_tracking=svc.usage_tracking,
        ).retrieve(user_id, query, max_results, endpoint="/api/ask")

        plan = outcome.plan
        retrieved_sources = outcome.sources

        warnings: list[str] = []
        if not outcome.semantic_available:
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
                "fts_query": outcome.fts_query,
                "embedding_model": svc.embeddings.model,
            }
        return jsonify(response)
    except Exception as e:
        return api_error_from_exception(e)


@bp.post("/reviews")
@require_auth
@require_quota("ai_calls", reserve_as="summarization")
def create_review():
    """Generate a cited review of a date window (7 or 30 days)."""
    user_id = g.user_id
    svc = get_services()
    data = json_object(required=False)

    period = (data.get("period") or "week").strip().lower()
    if period not in {"week", "month"}:
        return api_error("Body field 'period' must be 'week' or 'month'", 400)

    end_raw = (data.get("end_date") or "").strip()
    try:
        end_day = date.fromisoformat(end_raw) if end_raw else utc_today()
    except ValueError:
        return api_error("Body field 'end_date' must be an ISO date", 400)

    days = 7 if period == "week" else 30
    start_day = end_day - timedelta(days=days - 1)
    start = datetime.combine(start_day, time.min)
    end = datetime.combine(end_day, time.max)

    try:
        retrieval = AskRetrievalService(
            storage=svc.storage,
            planner=svc.planner,
            embeddings=svc.embeddings,
            usage_tracking=svc.usage_tracking,
        )
        sources = retrieval.retrieve_for_period(user_id, start, end)

        if not sources:
            # Nothing to review; do not charge for a model call that never ran.
            svc.usage_tracking.refund_ai_call(user_id, "summarization")
            review = empty_review(start, end)
            return jsonify(
                {
                    **review.model_dump(),
                    "digest_id": None,
                    "period": period,
                    "start": start_day.isoformat(),
                    "end": end_day.isoformat(),
                    "sources": [],
                }
            )

        previous_start = datetime.combine(start_day - timedelta(days=days), time.min)
        previous_end = start - timedelta(microseconds=1)
        previous_sources = retrieval.retrieve_for_period(
            user_id, previous_start, previous_end
        )

        reviewer = svc.reviewer or ReviewService()
        generation = require_external(
            lambda: reviewer.generate(
                start=start,
                end=end,
                sources=sources,
                previous_sources=previous_sources,
                return_usage=True,
            ),
            service="review service",
        )
        review = generation.review

        if generation.usage:
            svc.usage_tracking.record_usage(
                user_id=user_id,
                service_type="summarization",
                model=generation.model,
                prompt_tokens=generation.usage.prompt_tokens,
                completion_tokens=generation.usage.completion_tokens,
                total_tokens=generation.usage.total_tokens,
                latency_ms=generation.latency_ms,
                endpoint="/api/reviews",
                count_toward_quota=False,
            )
            _maybe_send_cost_alert(svc)

        payload = {
            "kind": "review",
            "period": period,
            "start": start_day.isoformat(),
            "end": end_day.isoformat(),
            "review": review.model_dump(),
            "sources": [_source_payload(source) for source in sources],
        }
        digest_id = svc.storage.save_digest(user_id, _json.dumps(payload))

        return jsonify(
            {
                **review.model_dump(),
                "digest_id": digest_id,
                "period": period,
                "start": start_day.isoformat(),
                "end": end_day.isoformat(),
                "sources": [_source_payload(source) for source in sources],
            }
        )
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
