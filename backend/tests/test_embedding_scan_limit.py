"""The SQLite semantic fallback must bound how many vectors it scores."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.database import NoteEmbedding


def _seed(storage, user_id: str, count: int) -> None:
    now = datetime.utcnow()
    with storage._session_scope() as session:
        for index in range(count):
            session.add(
                NoteEmbedding(
                    id=f"emb-{index}",
                    user_id=user_id,
                    note_id=f"note-{index}",
                    embedding_model="test-model",
                    content_hash=f"hash-{index}",
                    embedding=json.dumps([1.0, 0.0]),
                    created_at=now,
                    # Newest first: index 0 is the most recent.
                    updated_at=now - timedelta(minutes=index),
                )
            )


def test_semantic_search_only_scores_the_most_recent_embeddings(app):
    storage = app.extensions["services"].storage
    _seed(storage, "scan-user", count=5)

    hits = storage.semantic_search(
        "scan-user",
        json.dumps([1.0, 0.0]),
        limit=10,
        embedding_model="test-model",
        max_candidates=2,
    )

    assert {hit["note_id"] for hit in hits} == {"note-0", "note-1"}


def test_semantic_search_reports_scores_for_returned_rows(app):
    storage = app.extensions["services"].storage
    _seed(storage, "scan-user", count=3)

    hits = storage.semantic_search(
        "scan-user",
        json.dumps([1.0, 0.0]),
        limit=10,
        embedding_model="test-model",
        max_candidates=10,
    )

    assert len(hits) == 3
    assert all(hit["score"] == 1.0 for hit in hits)
