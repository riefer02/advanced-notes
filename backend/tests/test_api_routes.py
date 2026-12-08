from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import create_app
from app.services import s3_audio as _s3_audio
from app.services.container import Services
from app.services.models import NoteMetadata
from app.services.storage import NoteStorage
from tests.fake_embeddings import EmbeddingUsageFake
from tests.helpers import UsageReportingFake


class _FakeAsker:
    def answer(self, question, plan, notes):  # noqa: ANN001 - test fake
        class _Result:
            answer_markdown = "test answer"
            cited_note_ids = []
            followups = []

        return _Result()


class _FakeCategorizer:
    def categorize(self, transcription, existing_folders):  # noqa: ANN001 - test fake
        raise AssertionError("categorizer should not be called in these tests")


class _FakeSummarizer:
    def summarize(self, notes_content):  # noqa: ANN001 - test fake
        raise AssertionError("summarizer should not be called in these tests")

class _FakeEmbeddings(EmbeddingUsageFake):
    model = "test-embedding-model"

    def embed_text(self, text):
        return [0.0]

    def upsert_for_note(self, storage, user_id, note_id, title, content, tags=None, summary=None):
        return True


class _FakePlanner:
    def plan(self, *args, **kwargs):  # noqa: ANN001 - test fake
        raise AssertionError("planner should not be called in these tests")


class _FakeMealExtractor(UsageReportingFake):
    def extract(self, *args, **kwargs):  # noqa: ANN001 - test fake
        raise AssertionError("meal extractor should not be called in these tests")


class _FakeVinylExtractor(UsageReportingFake):
    model = "gpt-4.1-mini"

    def extract(self, image_urls):
        raise AssertionError("vinyl extractor should not be called in api route tests")


class _FakeUsageTracking:
    """Fake usage tracking service for tests."""

    def record_usage(self, **kwargs):  # noqa: ANN001
        return "test-usage-id"

    def get_current_usage(self, user_id):  # noqa: ANN001
        from datetime import UTC, datetime

        class _UsageSummary:
            period_start = datetime.now(UTC)
            period_end = datetime.now(UTC)
            transcription_minutes_used = 0.0
            transcription_minutes_limit = 100
            ai_calls_used = 0
            ai_calls_limit = 500
            estimated_cost_usd = 0.0
            tier = "free"

            def model_dump(self):
                return {
                    "user_id": user_id,
                    "period_start": self.period_start.isoformat(),
                    "period_end": self.period_end.isoformat(),
                    "transcription_minutes_used": self.transcription_minutes_used,
                    "transcription_minutes_limit": self.transcription_minutes_limit,
                    "ai_calls_used": self.ai_calls_used,
                    "ai_calls_limit": self.ai_calls_limit,
                    "estimated_cost_usd": self.estimated_cost_usd,
                    "tier": self.tier,
                }

        return _UsageSummary()

    def reserve_transcription_minutes(self, user_id, minutes=1.0):  # noqa: ANN001
        return self.check_quota(user_id, "transcription")

    def adjust_transcription_minutes(self, user_id, delta):  # noqa: ANN001
        return None

    def reserve_ai_call(self, user_id, service_type):  # noqa: ANN001
        return self.check_quota(user_id, "ai_calls")

    def refund_ai_call(self, user_id, service_type):  # noqa: ANN001
        return None

    def check_quota(self, user_id, service_type):  # noqa: ANN001
        from datetime import UTC, datetime

        class _QuotaCheck:
            allowed = True
            used = 0.0
            limit = 100.0 if service_type == "transcription" else 500.0
            unit = "minutes" if service_type == "transcription" else "calls"
            resets_at = datetime.now(UTC)
            warning = False

        return _QuotaCheck()

    def get_usage_history(self, user_id, limit=50, offset=0, service_type=None):  # noqa: ANN001
        return []

    def get_monthly_aggregate_cost(self):
        return 0.0


class _FakeEmailService:
    """Fake email service for tests."""

    def is_configured(self):
        return False

    def send_feedback_notification(self, **kwargs):
        return False

    def send_new_user_notification(self, **kwargs):
        return False

    def send_cost_threshold_alert(self, **kwargs):
        return False

    def send_error_notification(self, **kwargs):
        return False
    def send_delivery_problem_notification(self, **kwargs):
        return False
    def send_problem_report_notification(self, **kwargs):
        return False


def test_transcribe_uploads_audio_to_s3_and_links_clip(client, app, monkeypatch):  # noqa: ANN001
    # Avoid OpenAI dependency + complex downstream services; verify S3 upload + response shape.
    from app.routes import _helpers as _route_helpers
    from app.services import s3_audio as _s3_audio

    monkeypatch.setattr(_route_helpers, "transcribe_bytes", lambda *a, **k: ("hello", {"duration": 1.0, "model": "test"}))

    class _CatSuggestion:
        action = "create"
        folder_path = "inbox"
        filename = "test.md"
        tags = []
        confidence = 0.9
        reasoning = "test"

    class _UsageInfo:
        prompt_tokens = 100
        completion_tokens = 50
        total_tokens = 150

    class _CatResult:
        suggestion = _CatSuggestion()
        usage = _UsageInfo()
        model = "test-model"
        latency_ms = 120.0

    # Patch categorizer + embeddings to avoid touching OpenAI
    monkeypatch.setattr(
        app.extensions["services"].categorizer,
        "categorize",
        lambda *a, **k: _CatResult() if k.get("return_usage") else _CatSuggestion(),
    )
    monkeypatch.setattr(
        app.extensions["services"].embeddings,
        "embed_text",
        lambda *a, **k: [0.0],
        raising=False,
    )
    monkeypatch.setattr(
        app.extensions["services"].embeddings,
        "model",
        "test-embedding-model",
        raising=False,
    )
    monkeypatch.setattr(
        app.extensions["services"].storage,
        "dialect",
        "sqlite",
        raising=False,
    )

    uploaded: dict[str, str] = {}

    def _fake_put_object_bytes(*, storage_key: str, content_type: str, data: bytes) -> None:
        uploaded["storage_key"] = storage_key
        uploaded["content_type"] = content_type
        uploaded["bytes"] = str(len(data))

    monkeypatch.setattr(_s3_audio, "put_object_bytes", _fake_put_object_bytes)

    # Send a minimal audio body
    resp = client.post(
        "/api/transcribe",
        data=b"x" * 2000,
        headers={"X-Test-User-Id": "user-a", "Content-Type": "audio/m4a"},
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["text"] == "hello"
    assert "audio" in payload and payload["audio"]["clip_id"]
    assert uploaded["content_type"] == "audio/m4a"
    assert uploaded["storage_key"]

    note_id = payload["categorization"]["note_id"]
    clip = app.extensions["services"].storage.get_audio_clip(
        "user-a", payload["audio"]["clip_id"]
    )
    assert clip is not None
    assert clip.note_id == note_id
    assert clip.status == "ready"

    transcripts = client.get(
        f"/api/notes/{note_id}/transcripts", headers={"X-Test-User-Id": "user-a"}
    )
    assert transcripts.status_code == 200
    stored = transcripts.get_json()["transcripts"]
    assert len(stored) == 1
    assert stored[0]["text"] == "hello"


def test_transcribe_cleans_up_when_transcription_fails(client, app, monkeypatch):  # noqa: ANN001
    # Ensure we delete the uploaded object and mark the clip failed when transcription errors out.
    from app.routes import _helpers as _route_helpers
    from app.services import s3_audio as _s3_audio

    monkeypatch.setattr(_route_helpers, "transcribe_bytes", lambda *a, **k: (_ for _ in ()).throw(ValueError("bad audio")))

    deleted: list[str] = []

    monkeypatch.setattr(
        _s3_audio,
        "delete_object",
        lambda *, storage_key: deleted.append(storage_key),
    )

    failed: list[tuple[str, str]] = []

    def _record_failed(user_id: str, clip_id: str):
        failed.append((user_id, clip_id))
        return None

    monkeypatch.setattr(app.extensions["services"].storage, "mark_audio_clip_failed", _record_failed)

    # Prevent boto3 usage in tests.
    monkeypatch.setattr(_s3_audio, "put_object_bytes", lambda **kwargs: None)
    monkeypatch.setattr(_s3_audio, "object_key_for_clip", lambda **kwargs: "user-a/fixed.m4a")

    resp = client.post(
        "/api/transcribe",
        data=b"x" * 2000,
        headers={"X-Test-User-Id": "user-a", "Content-Type": "audio/m4a"},
    )
    assert resp.status_code == 400
    assert deleted == ["user-a/fixed.m4a"]
    assert failed and failed[0][0] == "user-a"


@pytest.fixture()
def app(tmp_path: Path, monkeypatch):  # noqa: ANN001 - pytest fixture
    monkeypatch.setenv("AUDIO_CLIPS_ENABLED", "true")
    test_db = tmp_path / "api_test.db"
    storage = NoteStorage(db_path=test_db)
    services = Services(
        storage=storage,
        embeddings=_FakeEmbeddings(),
        planner=_FakePlanner(),
        asker=_FakeAsker(),
        categorizer=_FakeCategorizer(),
        summarizer=_FakeSummarizer(),
        meal_extractor=_FakeMealExtractor(),
        vinyl_extractor=_FakeVinylExtractor(),
        usage_tracking=_FakeUsageTracking(),
        email=_FakeEmailService(),
    )

    app = create_app(testing=True, services=services)
    yield app


@pytest.fixture()
def client(app):
    return app.test_client()


def _stub_presign(url: str, method: str = "PUT"):
    return _s3_audio.PresignedRequest(
        url=url, method=method, expires_at="2099-01-01T00:00:00+00:00", headers={}
    )


def test_audio_clip_flow_is_user_scoped(client, app, monkeypatch):  # noqa: ANN001
    svc = app.extensions["services"]

    monkeypatch.setattr(
        _s3_audio,
        "presign_put_object",
        lambda **kwargs: _stub_presign("https://example.com/put", "PUT"),
    )
    monkeypatch.setattr(
        _s3_audio,
        "presign_get_object",
        lambda **kwargs: _stub_presign("https://example.com/get", "GET"),
    )
    monkeypatch.setattr(
        _s3_audio,
        "object_key_for_clip",
        lambda **kwargs: f"{kwargs['user_id']}/{kwargs['clip_id']}.m4a",
    )
    monkeypatch.setattr(
        _s3_audio,
        "head_object",
        lambda **kwargs: _s3_audio.ObjectHead(content_length=1234, content_type="audio/m4a"),
    )

    deleted: list[str] = []
    monkeypatch.setattr(_s3_audio, "delete_object", lambda *, storage_key: deleted.append(storage_key))

    # Create a note for user-a (optional association)
    note_id = svc.storage.save_note(
        user_id="user-a",
        content="hello",
        metadata=NoteMetadata(title="A", folder_path="x", tags=[]),
    )

    # Create upload session as user-a
    resp = client.post(
        "/api/audio-clips",
        json={"note_id": note_id, "mime_type": "audio/m4a", "bytes": 1234, "duration_ms": 1000},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    clip_id = payload["clip"]["id"]
    assert payload["upload"]["url"]

    # Other user cannot complete
    resp = client.post(
        f"/api/audio-clips/{clip_id}/complete",
        headers={"X-Test-User-Id": "user-b"},
    )
    assert resp.status_code == 404

    # Complete as user-a
    resp = client.post(
        f"/api/audio-clips/{clip_id}/complete",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["clip"]["status"] == "ready"

    # Playback as user-a returns presigned GET
    resp = client.get(
        f"/api/audio-clips/{clip_id}/playback",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["url"] == "https://example.com/get"

    # Other user cannot playback
    resp = client.get(
        f"/api/audio-clips/{clip_id}/playback",
        headers={"X-Test-User-Id": "user-b"},
    )
    assert resp.status_code == 404

    # Convenience route returns primary clip + playback
    resp = client.get(
        f"/api/notes/{note_id}/audio",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["clip"]["id"] == clip_id
    assert resp.get_json()["playback"]["url"] == "https://example.com/get"

    # Delete is user-scoped
    resp = client.delete(
        f"/api/audio-clips/{clip_id}",
        headers={"X-Test-User-Id": "user-b"},
    )
    assert resp.status_code == 404
    resp = client.delete(
        f"/api/audio-clips/{clip_id}",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["success"] is True
    assert deleted == [f"user-a/{clip_id}.m4a"]


def test_audio_clip_complete_requires_uploaded_object(client, app, monkeypatch):  # noqa: ANN001
    # /complete must verify the upload exists and matches metadata before marking ready.
    from app.services import s3_audio as _s3_audio

    monkeypatch.setattr(
        _s3_audio,
        "presign_put_object",
        lambda **kwargs: _stub_presign("https://example.com/put", "PUT"),
    )
    monkeypatch.setattr(
        _s3_audio,
        "object_key_for_clip",
        lambda **kwargs: f"{kwargs['user_id']}/{kwargs['clip_id']}.m4a",
    )

    # Create upload session
    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/m4a", "bytes": 1234},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    clip_id = resp.get_json()["clip"]["id"]

    # HEAD failure -> 409
    monkeypatch.setattr(_s3_audio, "head_object", lambda **kwargs: (_ for _ in ()).throw(Exception("404")))
    resp = client.post(
        f"/api/audio-clips/{clip_id}/complete",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 409

    # Size mismatch -> 409
    monkeypatch.setattr(
        _s3_audio,
        "head_object",
        lambda **kwargs: _s3_audio.ObjectHead(content_length=999, content_type="audio/m4a"),
    )
    resp = client.post(
        f"/api/audio-clips/{clip_id}/complete",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 409

    # Correct -> ready
    monkeypatch.setattr(
        _s3_audio,
        "head_object",
        lambda **kwargs: _s3_audio.ObjectHead(content_length=1234, content_type="audio/m4a"),
    )
    resp = client.post(
        f"/api/audio-clips/{clip_id}/complete",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["clip"]["status"] == "ready"


def test_delete_note_is_soft_and_purge_removes_audio(client, app, monkeypatch):  # noqa: ANN001
    # Soft delete keeps audio + history; permanent delete removes both.
    from app.services import s3_audio as _s3_audio

    monkeypatch.setattr(
        _s3_audio,
        "presign_put_object",
        lambda **kwargs: _stub_presign("https://example.com/put", "PUT"),
    )
    monkeypatch.setattr(
        _s3_audio,
        "presign_get_object",
        lambda **kwargs: _stub_presign("https://example.com/get", "GET"),
    )
    monkeypatch.setattr(
        _s3_audio,
        "object_key_for_clip",
        lambda **kwargs: f"{kwargs['user_id']}/{kwargs['clip_id']}.m4a",
    )
    monkeypatch.setattr(
        _s3_audio,
        "head_object",
        lambda **kwargs: _s3_audio.ObjectHead(content_length=1234, content_type="audio/m4a"),
    )

    deleted: list[str] = []
    monkeypatch.setattr(_s3_audio, "delete_object", lambda *, storage_key: deleted.append(storage_key))

    # Create a note
    note_id = app.extensions["services"].storage.save_note(
        user_id="user-a",
        content="hello",
        metadata=NoteMetadata(title="A", folder_path="x", tags=[]),
    )

    # Create a clip linked to the note and mark ready
    resp = client.post(
        "/api/audio-clips",
        json={"note_id": note_id, "mime_type": "audio/m4a", "bytes": 1234},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    clip_id = resp.get_json()["clip"]["id"]

    resp = client.post(
        f"/api/audio-clips/{clip_id}/complete",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200

    # Soft delete -> note moves to trash, audio is preserved
    resp = client.delete(
        f"/api/notes/{note_id}",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    assert deleted == []

    trash = client.get(
        "/api/notes?view=trash", headers={"X-Test-User-Id": "user-a"}
    ).get_json()
    assert trash["total"] == 1
    assert trash["notes"][0]["id"] == note_id

    resp = client.get(
        f"/api/audio-clips/{clip_id}/playback",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200

    # Permanent delete -> audio object and clip are removed
    resp = client.delete(
        f"/api/notes/{note_id}/permanent",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    assert deleted == [f"user-a/{clip_id}.m4a"]

    resp = client.get(
        f"/api/audio-clips/{clip_id}/playback",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 404


def test_list_notes_is_user_scoped(client, app):  # noqa: ANN001 - pytest fixtures
    svc = app.extensions["services"]

    note_a = svc.storage.save_note(
        user_id="user-a",
        content="hello from a",
        metadata=NoteMetadata(title="A", folder_path="x", tags=[]),
    )
    svc.storage.save_note(
        user_id="user-b",
        content="hello from b",
        metadata=NoteMetadata(title="B", folder_path="x", tags=[]),
    )

    resp = client.get("/api/notes", headers={"X-Test-User-Id": "user-a"})
    assert resp.status_code == 200
    payload = resp.get_json()
    ids = {n["id"] for n in payload["notes"]}
    assert note_a in ids
    assert len(ids) == 1


def test_get_note_404_when_other_user(client, app):  # noqa: ANN001 - pytest fixtures
    svc = app.extensions["services"]

    note_id = svc.storage.save_note(
        user_id="user-b",
        content="private",
        metadata=NoteMetadata(title="B", folder_path="x", tags=[]),
    )

    resp = client.get(f"/api/notes/{note_id}", headers={"X-Test-User-Id": "user-a"})
    assert resp.status_code == 404


def test_create_manual_note(client, app):  # noqa: ANN001 - pytest fixtures
    resp = client.post(
        "/api/notes",
        json={
            "title": "Grocery idea",
            "content": "Try the new ramen place on 5th",
            "folder_path": "inbox",
            "tags": ["Food", "food", "Ideas"],
        },
        headers={"X-Test-User-Id": "user-a"},
    )

    assert resp.status_code == 201
    note = resp.get_json()
    assert note["title"] == "Grocery idea"
    assert note["content"] == "Try the new ramen place on 5th"
    assert note["model_version"] == "manual"
    assert note["folder_path"] == "inbox"
    assert note["tags"] == ["food", "ideas"]
    assert note["word_count"] == 7

    # It must be visible through the normal user-scoped list, with a real total.
    listing = client.get("/api/notes", headers={"X-Test-User-Id": "user-a"}).get_json()
    assert listing["total"] == 1
    assert listing["notes"][0]["id"] == note["id"]

    # A different user cannot see it.
    other = client.get("/api/notes", headers={"X-Test-User-Id": "user-b"}).get_json()
    assert other["total"] == 0


def test_create_manual_note_defaults_title_from_content(client):  # noqa: ANN001
    resp = client.post(
        "/api/notes",
        json={"content": "First line becomes the title\nSecond line stays in body"},
        headers={"X-Test-User-Id": "user-a"},
    )

    assert resp.status_code == 201
    note = resp.get_json()
    assert note["title"] == "First line becomes the title"
    assert note["folder_path"] == "inbox"
    assert note["tags"] == []


def test_create_manual_note_requires_content(client):  # noqa: ANN001
    resp = client.post(
        "/api/notes",
        json={"content": "   ", "title": "Empty"},
        headers={"X-Test-User-Id": "user-a"},
    )

    assert resp.status_code == 400
    assert resp.get_json()["error"]


def test_ask_requires_query_field(client):  # noqa: ANN001 - pytest fixtures
    resp = client.post("/api/ask", json={}, headers={"X-Test-User-Id": "user-a"})
    assert resp.status_code == 400
    assert resp.get_json()["error"]


def test_audio_clips_disabled_returns_501(tmp_path, monkeypatch):  # noqa: ANN001
    """When AUDIO_CLIPS_ENABLED is false, audio endpoints return 501."""
    # Explicitly disable audio clips
    monkeypatch.setenv("AUDIO_CLIPS_ENABLED", "false")

    storage = NoteStorage(db_path=tmp_path / "disabled_test.db")
    services = Services(
        storage=storage,
        embeddings=_FakeEmbeddings(),
        planner=_FakePlanner(),
        asker=_FakeAsker(),
        categorizer=_FakeCategorizer(),
        summarizer=_FakeSummarizer(),
        meal_extractor=_FakeMealExtractor(),
        vinyl_extractor=_FakeVinylExtractor(),
        usage_tracking=_FakeUsageTracking(),
        email=_FakeEmailService(),
    )

    app = create_app(testing=True, services=services)
    client = app.test_client()

    # POST /api/audio-clips should return 501
    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": 1234},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 501
    assert "disabled" in resp.get_json()["error"].lower()

    # POST /api/transcribe should return 501
    resp = client.post(
        "/api/transcribe",
        data=b"x" * 2000,
        headers={"X-Test-User-Id": "user-a", "Content-Type": "audio/mp4"},
    )
    assert resp.status_code == 501


def test_audio_clip_complete_mime_type_mismatch(client, app, monkeypatch):  # noqa: ANN001
    """MIME type mismatch on complete returns 409."""
    monkeypatch.setattr(
        _s3_audio,
        "presign_put_object",
        lambda **kwargs: _stub_presign("https://example.com/put", "PUT"),
    )
    monkeypatch.setattr(
        _s3_audio,
        "object_key_for_clip",
        lambda **kwargs: f"{kwargs['user_id']}/{kwargs['clip_id']}.mp4",
    )

    # Create upload session with audio/mp4
    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": 1234},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    clip_id = resp.get_json()["clip"]["id"]

    # HEAD returns different content-type (audio/webm instead of audio/mp4)
    monkeypatch.setattr(
        _s3_audio,
        "head_object",
        lambda **kwargs: _s3_audio.ObjectHead(content_length=1234, content_type="audio/webm"),
    )

    resp = client.post(
        f"/api/audio-clips/{clip_id}/complete",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 409
    assert "content-type" in resp.get_json()["error"].lower()


def test_audio_clip_playback_not_ready_returns_409(client, app, monkeypatch):  # noqa: ANN001
    """Playback of clip that's not ready returns 409."""
    monkeypatch.setattr(
        _s3_audio,
        "presign_put_object",
        lambda **kwargs: _stub_presign("https://example.com/put", "PUT"),
    )
    monkeypatch.setattr(
        _s3_audio,
        "object_key_for_clip",
        lambda **kwargs: f"{kwargs['user_id']}/{kwargs['clip_id']}.mp4",
    )

    # Create upload session (status = pending)
    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": 1234},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 200
    clip_id = resp.get_json()["clip"]["id"]

    # Try to playback without completing
    resp = client.get(
        f"/api/audio-clips/{clip_id}/playback",
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 409
    assert "not ready" in resp.get_json()["error"].lower()


def test_transcribe_returns_400_for_empty_audio(client, app, monkeypatch):  # noqa: ANN001
    """POST /api/transcribe with empty body returns 400."""
    resp = client.post(
        "/api/transcribe",
        data=b"",
        headers={"X-Test-User-Id": "user-a", "Content-Type": "audio/mp4"},
    )
    assert resp.status_code == 400
    assert "no audio" in resp.get_json()["error"].lower()


def test_create_audio_clip_requires_mime_type(client):  # noqa: ANN001
    """POST /api/audio-clips without mime_type returns 400."""
    resp = client.post(
        "/api/audio-clips",
        json={"bytes": 1234},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 400
    assert "mime_type" in resp.get_json()["error"]


def test_create_audio_clip_requires_positive_bytes(client):  # noqa: ANN001
    """POST /api/audio-clips with bytes <= 0 returns 400."""
    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": 0},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 400
    assert "bytes" in resp.get_json()["error"]

    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": -100},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 400


def test_create_audio_clip_bytes_must_be_integer(client):  # noqa: ANN001
    """POST /api/audio-clips with non-integer bytes returns 400."""
    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": "not a number"},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 400
    assert "integer" in resp.get_json()["error"]


def test_create_audio_clip_rejects_oversized_declared_bytes(client):  # noqa: ANN001
    """Presigned uploads bypass MAX_CONTENT_LENGTH, so the declared size is capped."""
    from app.config import Config

    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": Config.MAX_AUDIO_BYTES + 1},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 413
    assert "too large" in resp.get_json()["error"].lower()


def test_create_audio_clip_rejects_non_audio_mime(client):  # noqa: ANN001
    """POST /api/audio-clips only accepts audio/* mime types."""
    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "text/html", "bytes": 1234},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert resp.status_code == 400
    assert "audio" in resp.get_json()["error"].lower()




def test_internal_error_does_not_leak_exception_text(client, app, monkeypatch):  # noqa: ANN001
    """500 responses must not echo exception text (paths, SQL, provider detail)."""
    secret = "secret-db-path-/var/lib/postgresql/data"

    def boom(**kwargs):  # noqa: ANN003, ARG001
        raise RuntimeError(secret)

    monkeypatch.setattr(app.extensions["services"].storage, "list_notes", boom)

    resp = client.get("/api/notes", headers={"X-Test-User-Id": "user-a"})
    assert resp.status_code == 500
    assert secret not in resp.get_data(as_text=True)
    assert resp.get_json()["error"] == "Internal server error"


def test_transcribe_falls_back_to_inbox_when_categorizer_fails(client, app, monkeypatch):  # noqa: ANN001
    """A categorization outage must not lose the transcript."""
    from app.routes import _helpers as _route_helpers
    from app.services import s3_audio as _s3_audio

    monkeypatch.setattr(
        _route_helpers,
        "transcribe_bytes",
        lambda *a, **k: ("hello", {"duration": 1.0, "model": "test"}),
    )

    def _categorizer_down(*args, **kwargs):  # noqa: ANN002, ANN003, ARG001
        raise RuntimeError("openai is down")

    monkeypatch.setattr(
        app.extensions["services"].categorizer, "categorize", _categorizer_down
    )
    monkeypatch.setattr(_s3_audio, "put_object_bytes", lambda **kwargs: None)

    resp = client.post(
        "/api/transcribe",
        data=b"x" * 2000,
        headers={"X-Test-User-Id": "user-a", "Content-Type": "audio/m4a"},
    )

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["text"] == "hello"
    assert payload["categorization"]["folder_path"] == "inbox"
    assert payload["categorization"]["confidence"] == 0.0


def test_transcribe_returns_503_when_asr_provider_fails(client, monkeypatch):  # noqa: ANN001
    """An upstream transcription outage is 503, not a leaked 500."""
    from app.routes import _helpers as _route_helpers
    from app.services import s3_audio as _s3_audio

    def _asr_down(*args, **kwargs):  # noqa: ANN002, ANN003, ARG001
        raise RuntimeError("secret upstream detail")

    monkeypatch.setattr(_route_helpers, "transcribe_bytes", _asr_down)
    monkeypatch.setattr(_s3_audio, "put_object_bytes", lambda **kwargs: None)
    monkeypatch.setattr(_s3_audio, "delete_object", lambda **kwargs: None)

    resp = client.post(
        "/api/transcribe",
        data=b"x" * 2000,
        headers={"X-Test-User-Id": "user-a", "Content-Type": "audio/m4a"},
    )

    assert resp.status_code == 503
    body = resp.get_data(as_text=True)
    assert "secret upstream detail" not in body


def test_feedback_is_rate_limited_per_user(client):  # noqa: ANN001
    """One user cannot flood the admin inbox; other users are unaffected."""
    headers = {"X-Test-User-Id": "feedback-user"}
    first = client.post(
        "/api/feedback",
        json={"feedback_type": "general", "title": "First"},
        headers=headers,
    )
    second = client.post(
        "/api/feedback",
        json={"feedback_type": "general", "title": "Second"},
        headers=headers,
    )
    other = client.post(
        "/api/feedback",
        json={"feedback_type": "general", "title": "Other user"},
        headers={"X-Test-User-Id": "other-feedback-user"},
    )

    assert first.status_code == 201
    assert second.status_code == 429
    assert other.status_code == 201


def test_caught_500_queues_a_structured_admin_alert(client, app, monkeypatch):  # noqa: ANN001
    """Caught route errors must reach the admin, not just the log."""
    from dataclasses import replace

    recorded: dict = {}

    class _Recorder:
        def send_error_notification(self, **kwargs):  # noqa: ANN003
            recorded.update(kwargs)
            return True

    monkeypatch.setattr(
        app.extensions["services"].storage,
        "list_notes",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("secret detail")),
    )
    app.extensions["services"] = replace(
        app.extensions["services"], email=_Recorder()
    )

    resp = client.get("/api/notes", headers={"X-Test-User-Id": "user-a"})

    assert resp.status_code == 500
    assert recorded["error_type"] == "RuntimeError"
    assert recorded["method"] == "GET"
    assert recorded["path"] == "/api/notes"
    assert recorded["user_id"] == "user-a"
    assert "secret detail" in recorded["error_message"]
    assert "traceback_text" in recorded


def test_ask_history_includes_cited_note_titles(client, app):  # noqa: ANN001
    """Ask history should resolve cited note IDs to titles for the UI."""
    svc = app.extensions["services"]
    note_id = svc.storage.save_note(
        user_id="user-a",
        content="I ate salmon and broccoli.",
        metadata=NoteMetadata(title="Salmon dinner", folder_path="meals", tags=["food"]),
    )
    ask_id = svc.storage.save_ask_history(
        user_id="user-a",
        query="What did I eat?",
        query_plan_json="{}",
        answer_markdown="You ate salmon.",
        cited_note_ids_json=json.dumps([note_id]),
    )

    resp = client.get("/api/ask-history", headers={"X-Test-User-Id": "user-a"})
    assert resp.status_code == 200
    payload = resp.get_json()
    item = next(i for i in payload["items"] if i["id"] == ask_id)
    assert item["cited_notes"] == [{"id": note_id, "title": "Salmon dinner"}]
    assert payload["total"] >= 1

    resp = client.get(f"/api/ask-history/{ask_id}", headers={"X-Test-User-Id": "user-a"})
    assert resp.status_code == 200
    assert resp.get_json()["cited_notes"] == [{"id": note_id, "title": "Salmon dinner"}]


def test_ask_history_tolerates_malformed_citations(client, app):  # noqa: ANN001
    """Malformed citation JSON should not break the history endpoints."""
    svc = app.extensions["services"]
    ask_id = svc.storage.save_ask_history(
        user_id="user-a",
        query="Broken entry",
        query_plan_json="{}",
        answer_markdown="Answer.",
        cited_note_ids_json="not-json",
    )

    resp = client.get(f"/api/ask-history/{ask_id}", headers={"X-Test-User-Id": "user-a"})
    assert resp.status_code == 200
    assert resp.get_json()["cited_notes"] == []

    # Citations from another user's notes are never resolved.
    other_note_id = svc.storage.save_note(
        user_id="user-b",
        content="Private",
        metadata=NoteMetadata(title="Private note", folder_path="x", tags=[]),
    )
    foreign_ask_id = svc.storage.save_ask_history(
        user_id="user-a",
        query="Foreign citation",
        query_plan_json="{}",
        answer_markdown="Answer.",
        cited_note_ids_json=json.dumps([other_note_id]),
    )
    resp = client.get(f"/api/ask-history/{foreign_ask_id}", headers={"X-Test-User-Id": "user-a"})
    assert resp.status_code == 200
    assert resp.get_json()["cited_notes"] == [{"id": other_note_id, "title": None}]


def test_transcribe_cleans_up_when_note_save_fails(client, app, monkeypatch):  # noqa: ANN001
    """A failure between ASR and the note commit must not orphan a ready clip.

    The note and the clip link now share one transaction, so a save failure
    rolls both back and the caller can retry without creating a duplicate note.
    """
    from app.routes import _helpers as _route_helpers
    from app.services import s3_audio as _s3_audio

    monkeypatch.setattr(
        _route_helpers,
        "transcribe_bytes",
        lambda *a, **k: ("hello", {"duration": 1.0, "model": "test-model"}),
    )
    # Force the degraded category path (no OpenAI call) via the fallback.
    monkeypatch.setattr(
        app.extensions["services"].categorizer,
        "categorize",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("planner down")),
    )
    monkeypatch.setattr(_s3_audio, "put_object_bytes", lambda **kwargs: None)
    monkeypatch.setattr(_s3_audio, "object_key_for_clip", lambda **kwargs: "user-a/clip.m4a")
    monkeypatch.setattr(
        app.extensions["services"].storage,
        "dialect",
        "sqlite",
        raising=False,
    )

    deleted: list[str] = []
    monkeypatch.setattr(
        _s3_audio, "delete_object", lambda *, storage_key: deleted.append(storage_key)
    )
    failed: list[str] = []
    monkeypatch.setattr(
        app.extensions["services"].storage,
        "mark_audio_clip_failed",
        lambda user_id, clip_id: failed.append(clip_id),
    )
    monkeypatch.setattr(
        app.extensions["services"].storage,
        "save_note",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("database blip")),
    )

    resp = client.post(
        "/api/transcribe",
        data=b"x" * 2000,
        headers={"X-Test-User-Id": "user-a", "Content-Type": "audio/m4a"},
    )

    assert resp.status_code == 500
    assert deleted == ["user-a/clip.m4a"]
    assert len(failed) == 1
    notes = client.get("/api/notes", headers={"X-Test-User-Id": "user-a"}).get_json()
    assert notes["notes"] == []


def test_audio_clip_upload_is_bounded_per_user(client, app, monkeypatch):  # noqa: ANN001
    """Pending direct-to-S3 uploads are capped instead of unbounded."""
    from app.config import Config

    monkeypatch.setattr(
        _s3_audio,
        "presign_put_object",
        lambda **kwargs: _stub_presign("https://example.com/put", "PUT"),
    )
    monkeypatch.setattr(
        _s3_audio,
        "object_key_for_clip",
        lambda **kwargs: f"{kwargs['user_id']}/{kwargs['clip_id']}.mp4",
    )
    monkeypatch.setattr(Config, "MAX_PENDING_AUDIO_CLIPS", 2, raising=False)
    monkeypatch.setattr(Config, "MAX_PENDING_AUDIO_BYTES", 10_000, raising=False)

    for _ in range(2):
        ok = client.post(
            "/api/audio-clips",
            json={"mime_type": "audio/mp4", "bytes": 1234},
            headers={"X-Test-User-Id": "user-a"},
        )
        assert ok.status_code == 200

    blocked = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": 1234},
        headers={"X-Test-User-Id": "user-a"},
    )
    assert blocked.status_code == 429

    # A different user still has their own allowance.
    other = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": 1234},
        headers={"X-Test-User-Id": "user-b"},
    )
    assert other.status_code == 200


def test_audio_clip_upload_presigns_the_declared_size(client, app, monkeypatch):  # noqa: ANN001
    """The presigned PUT must pin ContentLength to the costed size."""
    seen: dict[str, object] = {}

    def _capture(**kwargs):
        seen.update(kwargs)
        return _stub_presign("https://example.com/put", "PUT")

    monkeypatch.setattr(_s3_audio, "presign_put_object", _capture)
    monkeypatch.setattr(
        _s3_audio,
        "object_key_for_clip",
        lambda **kwargs: f"{kwargs['user_id']}/{kwargs['clip_id']}.mp4",
    )

    resp = client.post(
        "/api/audio-clips",
        json={"mime_type": "audio/mp4", "bytes": 4321},
        headers={"X-Test-User-Id": "user-a"},
    )

    assert resp.status_code == 200
    assert seen["expected_bytes"] == 4321
