from __future__ import annotations

import io
import json
import zipfile

from app.services.models import MealEntryMetadata, NoteMetadata


def _seed(storage, user_id: str) -> None:
    storage.save_note(
        user_id=user_id,
        content="Export body",
        metadata=NoteMetadata(title="Export note", folder_path="inbox", tags=["export", "test"]),
    )
    storage.create_todo(user_id, "Export todo", description="A task")
    storage.save_meal_entry(
        user_id=user_id,
        transcription="Soup and bread",
        metadata=MealEntryMetadata(meal_type="lunch", meal_date="2026-01-02", confidence=None),
        food_items=[{"name": "Soup", "portion": "1 bowl", "confidence": None}],
    )
    storage.save_vinyl_record(user_id, artist="Artist", album_title="Album")


def test_export_json_contains_user_data(client, app):
    storage = app.extensions["services"].storage
    _seed(storage, "user-a")

    response = client.get("/api/export?format=json", headers={"X-Test-User-Id": "user-a"})
    assert response.status_code == 200
    assert "attachment" in response.headers["Content-Disposition"]

    payload = json.loads(response.data)
    assert payload["notes"][0]["title"] == "Export note"
    assert payload["notes"][0]["view"] == "active"
    assert payload["todos"][0]["title"] == "Export todo"
    assert payload["meals"][0]["transcription"] == "Soup and bread"
    assert payload["vinyl"][0]["album_title"] == "Album"
    assert "export" in payload["tags"]
    assert payload["counts"]["notes"] == 1


def test_export_zip_contains_json_readme_and_markdown(client, app):
    storage = app.extensions["services"].storage
    _seed(storage, "user-a")

    response = client.get("/api/export?format=zip", headers={"X-Test-User-Id": "user-a"})
    assert response.status_code == 200
    assert response.mimetype == "application/zip"

    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        names = archive.namelist()
        assert "data.json" in names
        assert "README.txt" in names
        note_files = [name for name in names if name.startswith("notes/")]
        assert len(note_files) == 1
        assert "# Export note" in archive.read(note_files[0]).decode()
        assert json.loads(archive.read("data.json"))["notes"][0]["title"] == "Export note"


def test_export_is_user_scoped(client, app):
    storage = app.extensions["services"].storage
    _seed(storage, "user-a")
    storage.save_note(
        user_id="user-b",
        content="Private",
        metadata=NoteMetadata(title="Other user note", folder_path="inbox", tags=[]),
    )

    response = client.get("/api/export?format=json", headers={"X-Test-User-Id": "user-a"})
    payload = json.loads(response.data)
    titles = [note["title"] for note in payload["notes"]]
    assert "Other user note" not in titles


def test_export_rejects_unknown_format(client):
    response = client.get("/api/export?format=pdf", headers={"X-Test-User-Id": "user-a"})
    assert response.status_code == 400
    assert "format" in response.get_json()["error"]


def test_zip_includes_audio_bytes_when_provided():
    from app.routes.export import _zip_bytes

    payload = {
        "exported_at": "2026-01-01T00:00:00Z",
        "notes": [],
        "audio_clips": [],
    }

    data = _zip_bytes(payload, [("audio/clip.webm", b"audio-bytes")])

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.read("audio/clip.webm") == b"audio-bytes"
        assert "audio/*" in archive.read("README.txt").decode()


def test_zip_streams_audio_from_storage(monkeypatch):
    """Audio is copied out of object storage into the archive without buffering."""
    import io as _io

    from app.routes import export as export_routes
    from app.services import s3_audio as _s3_audio

    async_audio = b"streamed-audio-bytes"

    class _Body(_io.BytesIO):
        closed = False

        def close(self):  # noqa: D401 - mirrors StreamingBody.close
            type(self).closed = True
            super().close()

    monkeypatch.setattr(
        _s3_audio, "open_object_stream", lambda key: _Body(async_audio)
    )

    payload = {"exported_at": "2026-01-01T00:00:00Z", "notes": [], "audio_clips": []}
    buffer = _io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        skipped = export_routes._write_archive(
            archive, payload, audio_sources=[("audio/clip.webm", "prod/u/clip.webm")]
        )

    assert skipped == 0
    assert _Body.closed is True
    buffer.seek(0)
    with zipfile.ZipFile(buffer) as archive:
        assert archive.read("audio/clip.webm") == async_audio
        assert "Note text and transcripts are always included." in archive.read(
            "README.txt"
        ).decode()


def test_audio_sources_respects_the_size_budget(monkeypatch):
    from app.config import Config
    from app.routes import export as export_routes
    from app.services.models import AudioClip

    monkeypatch.setattr(Config, "MAX_EXPORT_AUDIO_BYTES", 100, raising=False)
    monkeypatch.setattr(
        Config, "audio_clips_enabled", classmethod(lambda cls: True), raising=False
    )

    clips = [
        AudioClip(
            id="a",
            user_id="u",
            storage_key="k/a.webm",
            mime_type="audio/webm",
            bytes=60,
            status="ready",
        ),
        AudioClip(
            id="b",
            user_id="u",
            storage_key="k/b.webm",
            mime_type="audio/webm",
            bytes=60,
            status="ready",
        ),
    ]

    sources, skipped = export_routes._audio_sources(clips)

    assert len(sources) == 1
    assert sources[0][0].startswith("audio/a.")
    assert skipped == 1
