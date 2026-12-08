from __future__ import annotations

from app.services.models import MealEntryMetadata, NoteMetadata


def _seed(storage, user_id: str = "u1") -> None:
    storage.save_note(
        user_id=user_id,
        content="Library note",
        metadata=NoteMetadata(title="Library note", folder_path="inbox", tags=["lib"]),
    )
    storage.create_todo(user_id, "Library todo", status="accepted")
    storage.save_meal_entry(
        user_id=user_id,
        transcription="Library meal",
        metadata=MealEntryMetadata(meal_type="lunch", meal_date="2026-02-03", confidence=None),
        food_items=[{"name": "Soup", "portion": None, "confidence": None}],
    )
    storage.save_vinyl_record(user_id, artist="Artist", album_title="Album")


def test_library_returns_every_kind(client, app):
    _seed(app.extensions["services"].storage)
    response = client.get("/api/library", headers={"X-Test-User-Id": "u1"})
    assert response.status_code == 200

    body = response.get_json()
    assert body["counts"] == {"note": 1, "meal": 1, "vinyl": 1, "todo": 1}
    kinds = {item["kind"] for item in body["items"]}
    assert kinds == {"note", "meal", "vinyl", "todo"}


def test_library_type_filter(client, app):
    _seed(app.extensions["services"].storage)
    response = client.get("/api/library?type=meal", headers={"X-Test-User-Id": "u1"})
    body = response.get_json()
    assert [item["kind"] for item in body["items"]] == ["meal"]
    assert body["counts"]["meal"] == 1
    assert body["counts"]["note"] == 0


def test_library_is_user_scoped_and_rejects_bad_type(client, app):
    _seed(app.extensions["services"].storage)
    _seed(app.extensions["services"].storage, "u2")

    response = client.get("/api/library", headers={"X-Test-User-Id": "u1"})
    titles = [
        item["data"].get("title") for item in response.get_json()["items"] if item["kind"] == "note"
    ]
    assert "Library note" in titles
    assert len(titles) == 1

    response = client.get("/api/library?type=pdf", headers={"X-Test-User-Id": "u1"})
    assert response.status_code == 400


def test_library_query_searches_all_domains(client, app):
    from urllib.parse import quote

    _seed(app.extensions["services"].storage)

    for needle, expected_kind in [
        ("Library note", "note"),
        ("Soup", "meal"),
        ("Artist", "vinyl"),
        ("Library todo", "todo"),
    ]:
        response = client.get(
            f"/api/library?q={quote(needle)}",
            headers={"X-Test-User-Id": "u1"},
        )
        assert response.status_code == 200
        items = response.get_json()["items"]
        assert any(item["kind"] == expected_kind for item in items), needle


def test_library_service_orders_items_and_reports_has_more(app):
    from app.services.library_service import LibraryService

    storage = app.extensions["services"].storage
    _seed(storage)
    service = LibraryService(storage)

    feed = service.feed("u1", limit=10)
    timestamps = [item["timestamp"] for item in feed.items]
    assert timestamps == sorted(timestamps, reverse=True)
    assert feed.has_more is False
    assert feed.limit == 10

    one_kind = service.feed("u1", limit=1, kind="note")
    assert [item["kind"] for item in one_kind.items] == ["note"]
    assert one_kind.has_more is True
    assert one_kind.counts == {"note": 1, "meal": 0, "vinyl": 0, "todo": 0}
