"""Review generation: period window, citations, empty state, and storage."""

from __future__ import annotations

from datetime import timedelta

from app.lib.clock import utc_now
from app.models import MealEntryMetadata, NoteMetadata
from app.services.ask_service import RetrievedSource
from app.services.embeddings import vector_to_json
from app.services.review_runner import build_review_window
from app.services.review_service import ReviewResult, ReviewService, empty_review, sanitize_review
from app.services.storage import NoteStorage
from tests.helpers import FakeReviewer, make_app


def _app(tmp_path, monkeypatch, reviewer=None):  # noqa: ANN001
    return make_app(tmp_path, monkeypatch=monkeypatch, reviewer=reviewer)


def test_review_uses_period_sources_and_saves_digest(tmp_path, monkeypatch):  # noqa: ANN001
    reviewer = FakeReviewer()
    app = _app(tmp_path, monkeypatch, reviewer)
    storage = app.extensions["services"].storage
    note_id = storage.save_note(
        user_id="user-a",
        content="I went for a run and wrote about how it felt.",
        metadata=NoteMetadata(title="Run", folder_path="inbox", tags=["health"]),
    )

    resp = app.test_client().post(
        "/api/reviews",
        json={"period": "week"},
        headers={"X-Test-User-Id": "user-a"},
    )

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["digest_id"]
    assert body["period"] == "week"
    assert body["sources"][0]["source_id"] == f"note:{note_id}"
    assert reviewer.calls[0]["sources"][0].source_id == f"note:{note_id}"

    saved = storage.get_digest("user-a", body["digest_id"])
    assert saved is not None
    assert '"kind": "review"' in saved.content
    assert note_id in saved.content


def test_review_empty_period_does_not_call_the_model(tmp_path, monkeypatch):  # noqa: ANN001
    reviewer = FakeReviewer()
    app = _app(tmp_path, monkeypatch, reviewer)

    resp = app.test_client().post(
        "/api/reviews",
        json={"period": "week"},
        headers={"X-Test-User-Id": "user-empty"},
    )

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["digest_id"] is None
    assert body["sources"] == []
    assert reviewer.calls == []


def test_review_rejects_unknown_period(tmp_path, monkeypatch):  # noqa: ANN001
    app = _app(tmp_path, monkeypatch)
    resp = app.test_client().post(
        "/api/reviews",
        json={"period": "quarter"},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 400


def test_week_review_excludes_older_captures(tmp_path, monkeypatch):  # noqa: ANN001
    reviewer = FakeReviewer()
    app = _app(tmp_path, monkeypatch, reviewer)
    storage = app.extensions["services"].storage

    old_id = storage.save_note(
        user_id="user-a",
        content="An old note from last month.",
        metadata=NoteMetadata(title="Old", folder_path="inbox"),
    )
    fresh_id = storage.save_note(
        user_id="user-a",
        content="A note from today.",
        metadata=NoteMetadata(title="Fresh", folder_path="inbox"),
    )
    old = utc_now() - timedelta(days=20)
    with storage._session_scope() as session:  # noqa: SLF001 - test helper
        from app.database import Note as NoteORM

        row = session.query(NoteORM).filter(NoteORM.id == old_id).one()
        row.created_at = old
        session.add(row)

    resp = app.test_client().post(
        "/api/reviews",
        json={"period": "week"},
        headers={"X-Test-User-Id": "user-a"},
    )

    assert resp.status_code == 200
    cited = {source.source_id for source in reviewer.calls[0]["sources"]}
    assert f"note:{fresh_id}" in cited
    assert f"note:{old_id}" not in cited


def test_semantic_meal_and_vinyl_search_are_user_scoped(tmp_path):  # noqa: ANN001
    storage = NoteStorage(db_path=tmp_path / "semantic.db")
    model = "test-embedding-model"

    meal_id = storage.save_meal_entry(
        "user-a",
        "Salmon and rice for dinner.",
        MealEntryMetadata(meal_type="dinner", meal_date="2026-12-10"),
    )
    other_meal_id = storage.save_meal_entry(
        "user-b",
        "Pizza for dinner.",
        MealEntryMetadata(meal_type="dinner", meal_date="2026-12-10"),
    )
    storage.upsert_meal_embedding(
        "user-a", meal_id, model, "a", vector_to_json([1.0, 0.0, 0.0])
    )
    storage.upsert_meal_embedding(
        "user-b", other_meal_id, model, "b", vector_to_json([1.0, 0.0, 0.0])
    )

    vinyl_id = storage.save_vinyl_record(
        "user-a", artist="Nina Simone", album_title="Pastel Blues"
    )
    storage.upsert_vinyl_embedding(
        "user-a", vinyl_id, model, "c", vector_to_json([1.0, 0.0, 0.0])
    )

    meal_hits = storage.semantic_search_meals(
        "user-a",
        vector_to_json([1.0, 0.0, 0.0]),
        limit=5,
        embedding_model=model,
    )
    vinyl_hits = storage.semantic_search_vinyl(
        "user-a",
        vector_to_json([1.0, 0.0, 0.0]),
        limit=5,
        embedding_model=model,
    )

    assert [hit["meal_entry_id"] for hit in meal_hits] == [meal_id]
    assert [hit["vinyl_record_id"] for hit in vinyl_hits] == [vinyl_id]


def test_review_storage_does_not_leak_another_users_sources(tmp_path, monkeypatch):  # noqa: ANN001
    reviewer = FakeReviewer()
    app = _app(tmp_path, monkeypatch, reviewer)
    storage = app.extensions["services"].storage

    mine = storage.save_note(
        user_id="user-a",
        content="My note.",
        metadata=NoteMetadata(title="Mine", folder_path="inbox"),
    )
    storage.save_note(
        user_id="user-b",
        content="Someone else's note.",
        metadata=NoteMetadata(title="Theirs", folder_path="inbox"),
    )

    resp = app.test_client().post(
        "/api/reviews",
        json={"period": "week"},
        headers={"X-Test-User-Id": "user-a"},
    )

    assert resp.status_code == 200
    source_ids = {source.source_id for source in reviewer.calls[0]["sources"]}
    assert source_ids == {f"note:{mine}"}


def test_review_prompt_names_the_period_and_citation_markers() -> None:
    service = ReviewService(client=object(), model="test-model")
    source = RetrievedSource(
        kind="note",
        source_id="note:abc",
        title="A note",
        updated_at="2026-12-10T12:00:00",
        tags=["health"],
        snippet="A short snippet.",
        score=0.0,
        content_excerpt="The full note body.",
    )

    prompt = service._build_prompt(
        start=utc_now(),
        end=utc_now(),
        sources=[source],
        previous_sources=[],
    )

    assert "REVIEW PERIOD:" in prompt
    assert "SOURCE_ID: note:abc" in prompt
    assert "[[note:<id>]]" in prompt
    assert "Do not invent events" in prompt


def test_empty_review_is_honest_about_the_period() -> None:
    now = utc_now()
    review = empty_review(now - timedelta(days=6), now)
    assert review.themes == []
    assert "no notes, meals, or records" in review.summary


def test_sanitize_review_drops_unknown_and_previous_citations() -> None:
    source = RetrievedSource(
        kind="note",
        source_id="note:keep",
        title="A note",
        updated_at="2026-12-10T12:00:00",
        tags=[],
        snippet="",
        score=0.0,
        content_excerpt="",
    )
    review = ReviewResult(
        headline="A week [[note:keep]]",
        summary="You ran [[note:keep]] and also [[note:drop]].",
        themes=["movement [[note:drop]]", "rest [[note:keep]]"],
        changes=[],
        open_loops=[],
        suggestions=["Keep going [[note:drop]]"],
        cited_source_ids=["note:keep", "note:drop"],
    )

    cleaned = sanitize_review(review, [source])

    assert "note:drop" not in cleaned.summary
    assert "note:drop" not in " ".join(cleaned.themes)
    assert "note:keep" in cleaned.summary
    assert "note:keep" not in cleaned.headline
    assert cleaned.cited_source_ids == ["note:keep"]


def test_review_result_caps_collections() -> None:
    review = ReviewResult(
        headline="x" * 300,
        summary="y" * 9000,
        themes=[f"theme {i}" for i in range(8)],
        changes=[f"change {i}" for i in range(8)],
        open_loops=[f"loop {i}" for i in range(8)],
        suggestions=[f"suggestion {i}" for i in range(8)],
        cited_source_ids=[f"note:{i}" for i in range(80)],
    )

    assert len(review.headline) == 200
    assert len(review.summary) == 8000
    assert len(review.themes) == 5
    assert len(review.changes) == 5
    assert len(review.open_loops) == 5
    assert len(review.suggestions) == 3
    assert len(review.cited_source_ids) == 50


def test_review_window_is_inclusive_and_compares_the_previous_period() -> None:
    window = build_review_window("week", "2026-12-12")

    assert window.start_day.isoformat() == "2026-12-06"
    assert window.end_day.isoformat() == "2026-12-12"
    assert window.previous_start.date().isoformat() == "2026-11-29"
    assert window.previous_end < window.start


def test_review_window_rejects_bad_input() -> None:
    import pytest

    with pytest.raises(ValueError):
        build_review_window("quarter", "2026-12-12")
    with pytest.raises(ValueError):
        build_review_window("week", "not-a-date")



