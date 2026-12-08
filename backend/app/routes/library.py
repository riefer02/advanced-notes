"""Unified Library feed: one request for notes, meals, vinyl, and tasks."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from ..auth import require_auth
from ..services.container import get_services
from ..services.library_service import KIND_SET, LibraryService
from ._helpers import api_error, api_error_from_exception

bp = Blueprint("library", __name__)

_KIND_HINT = "note, meal, vinyl, or todo"


@bp.get("/library")
@require_auth
def get_library():
    """Return the newest captures across every object type, newest first."""
    user_id = g.user_id
    svc = get_services()

    try:
        try:
            limit = max(1, min(int(request.args.get("limit", "25")), 100))
        except (TypeError, ValueError):
            return api_error("'limit' must be an integer", 400)

        kind = (request.args.get("type") or "").strip().lower()
        if kind and kind not in KIND_SET:
            return api_error(f"'type' must be {_KIND_HINT}", 400)

        query = (request.args.get("q") or "").strip()
        if len(query) > 200:
            return api_error("'q' must be 200 characters or less", 400)

        feed = LibraryService(svc.storage).feed(
            user_id, limit=limit, kind=kind or None, query=query
        )
        return jsonify(
            {
                "items": feed.items,
                "counts": feed.counts,
                "limit": feed.limit,
                "has_more": feed.has_more,
            }
        )
    except Exception as e:
        return api_error_from_exception(e)
