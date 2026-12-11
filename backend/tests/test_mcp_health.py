"""Readiness signal for the MCP embedding queue and audit backlog."""

from __future__ import annotations

from datetime import timedelta

from app.database import MCPPersonalToken, NoteEmbeddingJob
from app.lib.clock import utc_now
from app.models import NoteMetadata


def _storage(app):  # noqa: ANN001, ANN202
    return app.extensions["services"].storage


def test_mcp_health_is_ok_when_not_configured(client, monkeypatch):
    monkeypatch.delenv("MCP_RESOURCE_URL", raising=False)
    response = client.get("/api/health/mcp")
    assert response.status_code == 200
    body = response.get_json()
    assert body["enabled"] is False
    assert body["status"] == "ok"


def test_mcp_health_fails_when_worker_never_ran(app, client, monkeypatch):
    monkeypatch.setenv("MCP_RESOURCE_URL", "https://mcp.example.test/mcp")

    response = client.get("/api/health/mcp")

    assert response.status_code == 503
    body = response.get_json()
    assert body["status"] == "degraded"
    assert body["components"]["embedding_worker"]["status"] == "missing"
    assert body["components"]["embedding_worker"]["heartbeat_age_seconds"] is None


def test_mcp_health_reports_ok_with_fresh_heartbeat(app, client, monkeypatch):
    monkeypatch.setenv("MCP_RESOURCE_URL", "https://mcp.example.test/mcp")
    _storage(app).upsert_heartbeat("note-embedding-worker")

    response = client.get("/api/health/mcp")

    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "ok"
    assert body["components"]["embedding_worker"]["status"] == "ok"
    assert body["components"]["embedding_backlog"]["pending"] == 0
    assert body["components"]["revocations"]["pending"] == 0


def test_mcp_health_flags_stale_embedding_backlog(app, client, monkeypatch):
    monkeypatch.setenv("MCP_RESOURCE_URL", "https://mcp.example.test/mcp")
    storage = _storage(app)
    storage.upsert_heartbeat("note-embedding-worker")
    note_id = storage.save_note(
        "user-1", "body", NoteMetadata(title="queued", folder_path="inbox", source="manual")
    )
    with storage.engine.begin() as connection:
        connection.execute(
            NoteEmbeddingJob.__table__.insert().values(
                user_id="user-1",
                note_id=note_id,
                content_hash="a" * 64,
                available_at=utc_now() - timedelta(seconds=900),
                attempts=0,
            )
        )

    response = client.get("/api/health/mcp")

    assert response.status_code == 503
    body = response.get_json()
    assert body["components"]["embedding_backlog"]["status"] == "stale"
    assert body["components"]["embedding_backlog"]["oldest_pending_age_seconds"] >= 890


def test_mcp_health_flags_exhausted_embedding_jobs(app, client, monkeypatch):
    monkeypatch.setenv("MCP_RESOURCE_URL", "https://mcp.example.test/mcp")
    storage = _storage(app)
    storage.upsert_heartbeat("note-embedding-worker")
    note_id = storage.save_note(
        "user-1", "body", NoteMetadata(title="failed", folder_path="inbox", source="manual")
    )
    with storage.engine.begin() as connection:
        connection.execute(
            NoteEmbeddingJob.__table__.insert().values(
                user_id="user-1",
                note_id=note_id,
                content_hash="b" * 64,
                available_at=utc_now(),
                attempts=5,
                failed_at=utc_now(),
            )
        )

    response = client.get("/api/health/mcp")

    assert response.status_code == 503
    body = response.get_json()
    assert body["components"]["embedding_backlog"]["status"] == "failed"
    assert body["components"]["embedding_backlog"]["exhausted"] == 1


def test_mcp_health_flags_stale_revocation_backlog(app, client, monkeypatch):
    monkeypatch.setenv("MCP_RESOURCE_URL", "https://mcp.example.test/mcp")
    storage = _storage(app)
    storage.upsert_heartbeat("note-embedding-worker")
    info, _ = storage.create_mcp_token(
        "user-1",
        label="stale revocation",
        scopes=["notes:read"],
        expires_in_days=7,
        resource="https://mcp.example.test/mcp",
        digest_key="k" * 32,
    )
    with storage.engine.begin() as connection:
        connection.execute(
            MCPPersonalToken.__table__.update()
            .where(MCPPersonalToken.id == info.id)
            .values(
                revoked_at=utc_now() - timedelta(seconds=1200),
                revocation_audit_pending=True,
            )
        )

    response = client.get("/api/health/mcp")

    assert response.status_code == 503
    body = response.get_json()
    assert body["components"]["revocations"]["status"] == "stale"
    assert body["components"]["revocations"]["pending"] == 1
    assert body["components"]["revocations"]["oldest_pending_age_seconds"] >= 1190


def test_mcp_health_names_the_failing_signal(app, client, monkeypatch):
    monkeypatch.setenv("MCP_RESOURCE_URL", "https://mcp.example.test/mcp")
    storage = _storage(app)
    storage.upsert_heartbeat("note-embedding-worker")

    def unavailable():
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(storage, "get_note_embedding_backlog", unavailable)

    response = client.get("/api/health/mcp")

    assert response.status_code == 503
    body = response.get_json()
    assert body["components"]["embedding_backlog"]["status"] == "unknown"
    assert body["components"]["embedding_backlog"]["pending"] is None
    assert body["components"]["embedding_worker"]["status"] == "ok"
    assert body["components"]["revocations"]["status"] == "ok"
