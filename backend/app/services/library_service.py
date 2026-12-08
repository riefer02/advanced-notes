"""Unified Library feed: notes, meals, vinyl and tasks in one ordered list.

The route only validates input; fetching, shaping and ordering every object
type live here, so each source is one table entry instead of a copy-pasted
block (rule 1/7).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

KINDS: tuple[str, ...] = ("note", "meal", "vinyl", "todo")
KIND_SET = frozenset(KINDS)

# The vinyl "library" is unbounded in time, unlike meals which need a range.
_MEAL_DATE_START = "1900-01-01"
_MEAL_DATE_END = "2100-12-31"


@dataclass(frozen=True)
class LibraryFeed:
    """One page of the combined feed."""

    items: list[dict]
    counts: dict[str, int]
    limit: int
    has_more: bool


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else ""


def _fetch_notes(storage, user_id: str, limit: int, query: str) -> list:
    if query:
        return [hit.note for hit in storage.search_notes(user_id, query, limit=limit)]
    return storage.list_notes(user_id, limit=limit)


def _fetch_meals(storage, user_id: str, limit: int, query: str) -> list:
    if query:
        return storage.search_meals(user_id, query, limit=limit)
    return storage.list_meals_by_date_range(
        user_id,
        start_date=_MEAL_DATE_START,
        end_date=_MEAL_DATE_END,
        limit=limit,
    )


def _fetch_vinyl(storage, user_id: str, limit: int, query: str) -> list:
    return storage.list_vinyl_records(user_id, limit=limit, search=query or None)


def _fetch_todos(storage, user_id: str, limit: int, query: str) -> list:
    todos = [t for t in storage.list_todos(user_id, limit=limit) if t.status != "suggested"]
    if not query:
        return todos
    needle = query.lower()
    return [
        todo
        for todo in todos
        if needle in (todo.title or "").lower() or needle in (todo.description or "").lower()
    ]


_FETCHERS: dict[str, Callable[[object, str, int, str], list]] = {
    "note": _fetch_notes,
    "meal": _fetch_meals,
    "vinyl": _fetch_vinyl,
    "todo": _fetch_todos,
}

_TIMESTAMPS: dict[str, Callable[[object], datetime | None]] = {
    "note": lambda row: row.updated_at or row.created_at,
    "meal": lambda row: row.created_at,
    "vinyl": lambda row: row.created_at,
    "todo": lambda row: row.created_at,
}


class LibraryService:
    """Builds the cross-object feed over a storage facade."""

    def __init__(self, storage) -> None:
        self._storage = storage

    def feed(
        self,
        user_id: str,
        *,
        limit: int,
        kind: str | None = None,
        query: str = "",
    ) -> LibraryFeed:
        counts = dict.fromkeys(KINDS, 0)
        items: list[dict] = []
        has_more = False

        for candidate in KINDS:
            if kind and candidate != kind:
                continue
            rows = _FETCHERS[candidate](self._storage, user_id, limit, query)
            counts[candidate] = len(rows)
            # The fetch is capped at `limit`; a full page means there may be more.
            has_more = has_more or len(rows) >= limit
            for row in rows:
                items.append(
                    {
                        "kind": candidate,
                        "id": row.id,
                        "timestamp": _iso(_TIMESTAMPS[candidate](row)),
                        "data": row.model_dump(mode="json"),
                    }
                )

        items.sort(key=lambda item: item["timestamp"], reverse=True)
        return LibraryFeed(items=items, counts=counts, limit=limit, has_more=has_more)
