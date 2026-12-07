"""Exercise real MCP writes, personal credentials, and transaction boundaries."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import ProgrammingError, SQLAlchemyError
from starlette.testclient import TestClient

from app import create_app
from app.database import MCPAuditEvent, MCPWriteCounter, MCPWriteOperation, NoteEmbeddingJob
from app.mcp_gateway import GatewaySettings, create_gateway
from app.services.embeddings import vector_to_json, vector_to_pg_literal
from app.services.mcp import mcp_allowed_subjects
from app.services.models import NoteMetadata
from app.services.storage import NoteStorage
from app.services.storage.mcp import InvalidPersonalTokenError, MCPAccountDeletedError
from app.services.storage.mcp_audit import InvalidAuditCursorError
from app.services.storage.mcp_writes import NoteWriteError
from app.services.storage.notes import NoteVersionConflictError
from tests.test_mcp_gateway import ISSUER, MODERN, TestVerifier
from tests.test_mcp_gateway import database as shared_database

database = shared_database

RESOURCE = "https://mcp.example.test/mcp"
DIGEST_KEY = "personal-token-key-for-tests".ljust(32, "-")
WRITE_KEY = "idempotency-key-for-tests".ljust(32, "-")
TOKEN_PATH = "/api/integrations/tokens"
AUDIT_PATH = "/api/integrations/audit"


def issue(storage, user_id, scopes):
    return storage.create_mcp_token(
        user_id,
        label="Integration test",
        scopes=scopes,
        expires_in_days=30,
        resource=RESOURCE,
        digest_key=DIGEST_KEY,
    )


@pytest.fixture
def gateway(database):
    storage, runtime_url, alice, bob = database
    app = create_gateway(
        GatewaySettings(RESOURCE, ISSUER, "https://chisos.example.test"),
        database_url=runtime_url,
        cursor_signing_key="c" * 32,
        verifier=TestVerifier(RESOURCE, alice, bob),
        pat_digest_key=DIGEST_KEY,
        write_fingerprint_key=WRITE_KEY,
    )
    with TestClient(app, base_url=RESOURCE.removesuffix("/mcp")) as client:
        yield client


def call(client, token, name, **arguments):
    return client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": MODERN,
            "Mcp-Method": "tools/call",
            "Mcp-Name": name,
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": name,
                "arguments": arguments,
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": MODERN,
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
            },
        },
    )


def result(response):
    assert response.status_code == 200, response.text
    assert "result" in response.json(), response.text
    return response.json()["result"]["structuredContent"]


def test_personal_token_crud_and_delayed_retries(database, gateway):
    storage, _, alice, bob = database
    _, token = issue(storage, alice, ["notes:read", "notes:create", "notes:update", "notes:delete"])
    _, stranger = issue(storage, bob, ["notes:update", "notes:delete"])
    create_key = "mcp-create-key-000001"
    create = result(
        call(
            gateway,
            token,
            "create_note",
            content=" Test body ",
            summary="A summary",
            idempotency_key=create_key,
            tags=[" Desk ", "desk"],
            folder_path="/ work /",
        )
    )
    assert create["version"] == 1
    note_id = create["id"]
    repeat = result(
        call(
            gateway,
            token,
            "create_note",
            title="Test body",
            content="Test body",
            summary="A summary",
            idempotency_key=create_key,
            tags=["desk"],
            folder_path="work",
        )
    )
    assert repeat == {**create, "replayed": True}
    assert (
        result(
            call(gateway, token, "create_note", content="Different", idempotency_key=create_key)
        )["code"]
        == "idempotency_conflict"
    )
    assert result(call(gateway, stranger, "delete_note", note_id=note_id))["code"] == "not_found"

    change = {
        "note_id": note_id,
        "expected_version": 1,
        "idempotency_key": "mcp-update-key-000001",
        "title": "New title",
        "summary": None,
    }
    updated = result(call(gateway, token, "update_note", **change))
    assert updated["version"] == 2
    assert result(call(gateway, token, "update_note", **change)) == {**updated, "replayed": True}
    unchanged = result(
        call(
            gateway,
            token,
            "update_note",
            **{
                **change,
                "expected_version": 2,
                "idempotency_key": "mcp-update-key-000002",
            },
        )
    )
    assert unchanged["version"] == 2
    detail = result(call(gateway, token, "get_note", note_id=note_id))
    assert (detail["content"], detail["summary"], detail["tags"], detail["folder_path"]) == (
        "Test body",
        None,
        ["desk"],
        "work",
    )
    stale = result(
        call(
            gateway,
            token,
            "update_note",
            **{
                **change,
                "idempotency_key": "mcp-update-key-000003",
            },
        )
    )
    assert stale == {
        "code": "version_conflict",
        "current_version": 2,
        "message": "The note changed. Read it again before editing.",
    }

    delete_args = {
        "note_id": note_id,
        "expected_version": 2,
        "idempotency_key": "mcp-delete-key-000001",
    }
    trashed = result(call(gateway, token, "delete_note", **delete_args))
    assert trashed["version"] == 2 and trashed["already_trashed"] is False
    retry = result(call(gateway, token, "delete_note", note_id=note_id))
    assert retry["already_trashed"] is True and retry["deleted_at"] == trashed["deleted_at"]
    unavailable = result(call(gateway, token, "update_note", **change))
    assert unavailable["code"] == "note_unavailable"
    assert (
        result(
            call(
                gateway,
                token,
                "update_note",
                **{
                    **change,
                    "idempotency_key": "mcp-update-key-000004",
                },
            )
        )["code"]
        == "note_trashed"
    )
    assert result(call(gateway, token, "restore_note", note_id=note_id))["restored"] is True
    assert result(call(gateway, token, "delete_note", **delete_args)) == {
        **trashed,
        "replayed": True,
    }
    assert storage.get_note(alice, note_id).deleted_at is None
    assert result(call(gateway, token, "restore_note", note_id=note_id))["restored"] is False
    with storage.engine.connect() as connection:
        accounts = connection.execute(
            select(MCPWriteCounter.action, MCPWriteCounter.count).where(
                MCPWriteCounter.user_id == alice, MCPWriteCounter.action.like("%:day")
            )
        ).all()
    assert dict(accounts) == {"create:day": 1, "update:day": 1, "trash:day": 2, "audit:day": 10}


def test_write_grants_prohibit_hard_delete(database):
    owner, url, _, _ = database
    if owner.dialect != "postgresql":
        pytest.skip("Write-role grants are checked against PostgreSQL.")
    runtime = NoteStorage(database_url=url, initialize_sqlite=False)
    try:
        for statement in (
            "DELETE FROM notes WHERE false",
            "UPDATE notes SET user_id = user_id WHERE false",
            "UPDATE mcp_personal_tokens SET revoked_at = now() WHERE false",
            "SELECT id FROM mcp_audit_events LIMIT 0",
            "UPDATE mcp_audit_events SET action = 'update' WHERE false",
            "DELETE FROM mcp_audit_events WHERE false",
            "SELECT user_id FROM user_profiles LIMIT 0",
        ):
            with runtime.engine.connect() as connection, pytest.raises(ProgrammingError) as exc:
                connection.execute(text(statement))
            assert exc.value.orig.pgcode == "42501"
    finally:
        runtime.engine.dispose()


@pytest.mark.parametrize("allow_pilot", [True, False], ids=["enrolled", "missing-allowlist"])
def test_pilot_restricts_valid_gateway_credentials(database, monkeypatch, allow_pilot):
    storage, url, alice, bob = database
    if allow_pilot:
        monkeypatch.setenv("MCP_ALLOWED_SUBJECTS", alice)
    else:
        monkeypatch.delenv("MCP_ALLOWED_SUBJECTS", raising=False)
    _, alice_pat = issue(storage, alice, ["notes:read"])
    _, bob_pat = issue(storage, bob, ["notes:read"])
    app = create_gateway(
        GatewaySettings(
            RESOURCE, ISSUER, "https://chisos.example.test", allowed_subjects=mcp_allowed_subjects()
        ),
        database_url=url,
        cursor_signing_key="c" * 32,
        verifier=TestVerifier(RESOURCE, alice, bob),
        pat_digest_key=DIGEST_KEY,
    )
    with TestClient(app, base_url=RESOURCE.removesuffix("/mcp")) as client:
        expected = 200 if allow_pilot else 401
        assert call(client, "alice", "list_notes").status_code == expected
        assert call(client, alice_pat, "list_notes").status_code == expected
        assert call(client, "bob", "list_notes").status_code == 401
        assert call(client, bob_pat, "list_notes").status_code == 401


def test_cross_account_scope_revoke_and_purge(database, gateway):
    owner, url, alice, bob = database
    info, token = issue(owner, alice, ["notes:create"])
    _, other_token = issue(owner, bob, ["notes:create"])
    key = "mcp-create-key-000001"
    assert call(gateway, token, "list_notes").status_code == 403
    assert (
        call(gateway, "alice", "create_note", content="Hello", idempotency_key=key).status_code
        == 403
    )
    a = result(call(gateway, token, "create_note", content="Alice's note", idempotency_key=key))
    b = result(call(gateway, other_token, "create_note", content="Bob's note", idempotency_key=key))
    assert a["id"] != b["id"]
    assert not owner.revoke_mcp_tokens(bob, info.id)
    assert owner.revoke_mcp_tokens(alice, info.id)
    assert (
        call(gateway, token, "create_note", content="Hello", idempotency_key=key).status_code == 401
    )

    runtime = NoteStorage(database_url=url, initialize_sqlite=False)
    try:
        with pytest.raises(InvalidPersonalTokenError):
            runtime.write_mcp_note(
                alice,
                "create",
                patch={"title": "x", "content": "x", "folder_path": "inbox"},
                idempotency_key="mcp-create-key-revoked",
                fingerprint_key=WRITE_KEY,
                token_id=info.id,
            )
    finally:
        runtime.engine.dispose()
    owner.purge_user_data(bob)
    assert owner.list_mcp_audit_events(bob, limit=10).events == []
    assert call(gateway, other_token, "list_notes").status_code == 401
    assert call(gateway, "bob", "list_notes").status_code == 401
    with pytest.raises(MCPAccountDeletedError):
        issue(owner, bob, ["notes:read"])
    assert owner.get_note(alice, a["id"])


def test_concurrent_create_retries_and_rollback(database, monkeypatch):
    owner, url, alice, _ = database
    runtime = NoteStorage(database_url=url, initialize_sqlite=False)
    options = {
        "patch": {"title": "Concurrent", "content": "Body", "folder_path": "inbox", "tags": []},
        "idempotency_key": "same-concurrent-key-01",
        "fingerprint_key": WRITE_KEY,
    }

    def create():
        return runtime.write_mcp_note(alice, "create", **options)

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            receipts = list(pool.map(lambda _: create(), range(4)))
        assert len({item.id for item in receipts}) == 1
        assert sum(not item.replayed for item in receipts) == 1
        events = owner.list_mcp_audit_events(alice, limit=10).events
        assert sorted(event.outcome for event in events) == [
            "changed",
            "replayed",
            "replayed",
            "replayed",
        ]
        assert {event.note_id for event in events} == {receipts[0].id}
        original = next(event for event in events if event.outcome == "changed")
        assert {event.original_event_id for event in events if event.outcome == "replayed"} == {
            original.id
        }
        assert owner.get_note_count(alice) == 1
        with owner.engine.connect() as connection:
            assert (
                connection.scalar(
                    select(func.count())
                    .select_from(NoteEmbeddingJob)
                    .where(NoteEmbeddingJob.user_id == alice)
                )
                == 1
            )

        with monkeypatch.context() as mock:

            def no_quota(*args):
                raise NoteWriteError("rate_limited", "Quota exhausted", retry_after=10)

            mock.setattr("app.services.storage.mcp_writes._consume_write_quota", no_quota)
            with pytest.raises(NoteWriteError, match="Quota exhausted"):
                runtime.write_mcp_note(
                    alice,
                    "create",
                    **{
                        **options,
                        "idempotency_key": "another-concurrent-key",
                    },
                )
        assert owner.get_note_count(alice) == 1
        retry = runtime.write_mcp_note(
            alice,
            "create",
            **{
                **options,
                "idempotency_key": "another-concurrent-key",
            },
        )
        assert retry.id != receipts[0].id and not retry.replayed
    finally:
        runtime.engine.dispose()


def test_audit_failure_rolls_back_note_and_retry_receipt(database, monkeypatch):
    owner, _, alice, _ = database
    options = {
        "patch": {"title": "Audit failure", "content": "Body", "folder_path": "inbox"},
        "idempotency_key": "failed-audit-retry-key",
        "fingerprint_key": WRITE_KEY,
    }

    def fail_append(*args, **kwargs):
        raise SQLAlchemyError("Audit write failed")

    with monkeypatch.context() as patch:
        patch.setattr("app.services.storage.mcp_writes.append_mcp_audit_event", fail_append)
        with pytest.raises(SQLAlchemyError, match="Audit write failed"):
            owner.write_mcp_note(alice, "create", **options)

    assert owner.get_note_count(alice) == 0
    with owner.engine.connect() as connection:
        for table in (MCPAuditEvent, MCPWriteCounter, MCPWriteOperation, NoteEmbeddingJob):
            count = select(func.count()).select_from(table).where(table.user_id == alice)
            assert connection.scalar(count) == 0
    assert not owner.write_mcp_note(alice, "create", **options).replayed


def test_audit_write_limit_is_shared_by_credentials_and_covers_replay_and_noop(
    database, gateway, monkeypatch
):
    storage, _, alice, bob = database
    _, first = issue(storage, alice, ["notes:create", "notes:update"])
    _, second = issue(storage, alice, ["notes:create", "notes:update"])
    _, other = issue(storage, bob, ["notes:create"])
    now = datetime.now(UTC).replace(tzinfo=None, second=0, microsecond=0)
    monkeypatch.setattr("app.services.storage.mcp_writes.utc_now", lambda: now)
    monkeypatch.setattr("app.services.storage.mcp_writes._AUDIT_WRITE_LIMITS", (3, 10))
    args = {"content": "Quota test", "idempotency_key": "audit-limit-create-key"}
    created = result(call(gateway, first, "create_note", **args))
    assert result(call(gateway, second, "create_note", **args))["replayed"]
    unchanged = result(
        call(
            gateway,
            second,
            "update_note",
            note_id=created["id"],
            expected_version=1,
            idempotency_key="audit-limit-update-key",
            title="Quota test",
        )
    )
    assert unchanged["version"] == 1
    assert result(call(gateway, first, "create_note", **args))["code"] == "rate_limited"
    assert result(call(gateway, other, "create_note", **args))["id"] != created["id"]
    outcomes = [event.outcome for event in storage.list_mcp_audit_events(alice, limit=10).events]
    assert sorted(outcome for outcome in outcomes if outcome != "succeeded") == [
        "changed",
        "replayed",
        "unchanged",
    ]
    now += timedelta(minutes=1)
    assert result(call(gateway, first, "create_note", **args))["replayed"]


def test_pre_audit_receipt_replays_without_an_original_event(database, gateway):
    storage, _, alice, _ = database
    _, secret = issue(storage, alice, ["notes:create"])
    args = {"content": "Earlier receipt", "idempotency_key": "pre-audit-receipt-key"}
    created = result(call(gateway, secret, "create_note", **args))
    with storage.engine.begin() as connection:
        operation = MCPWriteOperation.user_id == alice
        receipt = connection.scalar(select(MCPWriteOperation.receipt).where(operation))
        receipt.pop("audit_event_id")
        connection.execute(update(MCPWriteOperation).where(operation).values(receipt=receipt))
    assert result(call(gateway, secret, "create_note", **args)) == {**created, "replayed": True}
    replay = next(
        event
        for event in storage.list_mcp_audit_events(alice, limit=10).events
        if event.outcome == "replayed"
    )
    assert replay.original_event_id is None


def test_revocation_commits_before_audit_and_reconciles_once(database, monkeypatch):
    storage, _, alice, _ = database
    info, secret = issue(storage, alice, ["notes:read"])
    now = datetime.now(UTC).replace(tzinfo=None)
    monkeypatch.setattr("app.services.storage.mcp.utc_now", lambda: now)

    def fail_append(*args, **kwargs):
        raise SQLAlchemyError("Audit unavailable")

    with monkeypatch.context() as patch:
        patch.setattr("app.services.storage.mcp_audit.append_mcp_audit_event", fail_append)
        assert storage.revoke_mcp_tokens(alice, info.id)
        assert storage.resolve_mcp_token(secret, digest_key=DIGEST_KEY, resource=RESOURCE) is None
        assert [
            event.action for event in storage.list_mcp_audit_events(alice, limit=10).events
        ] == ["issue_token"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: storage.reconcile_mcp_revocation_audit(), range(3)))
    assert storage.revoke_mcp_tokens(alice, info.id)
    events = storage.list_mcp_audit_events(alice, limit=10).events
    (revoked,) = [event for event in events if event.action == "revoke_token"]
    assert revoked.credential_id == info.id
    assert revoked.occurred_at == now.replace(tzinfo=UTC)


def test_retry_after_credential_rotation_and_lifecycle_change(database, gateway):
    storage, _, alice, _ = database
    original, token = issue(storage, alice, ["notes:create"])
    args = {"content": "Rotate me", "idempotency_key": "rotated-token-key-01"}
    created = result(call(gateway, token, "create_note", **args))
    storage.revoke_mcp_tokens(alice, original.id)
    assert call(gateway, token, "create_note", **args).status_code == 401

    _, replacement = issue(storage, alice, ["notes:create", "notes:delete"])
    assert result(call(gateway, replacement, "create_note", **args)) == {
        **created,
        "replayed": True,
    }
    note_id = created["id"]
    assert storage.delete_note(alice, note_id)
    restore_args = {"note_id": note_id, "idempotency_key": "delayed-restore-key-01"}
    restored = result(call(gateway, replacement, "restore_note", **restore_args))
    assert restored["restored"] is True

    assert storage.delete_note(alice, note_id)
    assert result(call(gateway, replacement, "restore_note", **restore_args)) == {
        **restored,
        "replayed": True,
    }
    assert storage.get_note(alice, note_id).deleted_at is not None
    assert storage.purge_note(alice, note_id)
    assert result(call(gateway, replacement, "create_note", **args))["code"] == "note_unavailable"
    assert storage.get_note_count(alice) == 0


def test_browser_edit_claim_refuses_note_concurrently_trashed(database, monkeypatch):
    storage, _, alice, _ = database
    note_id = storage.save_note(
        alice, "Original body", NoteMetadata(title="Original title", folder_path="inbox")
    )
    claim = storage._claim_version

    def trash_before_claim(session, user_id, note_id, current):
        assert storage.delete_note(user_id, note_id)
        return claim(session, user_id, note_id, current)

    monkeypatch.setattr(storage, "_claim_version", trash_before_claim)
    with pytest.raises(NoteVersionConflictError):
        storage.update_note(alice, note_id, content="Racing edit", expected_version=1)
    note = storage.get_note(alice, note_id)
    assert note.deleted_at and note.version == 1 and note.content == "Original body"


def test_write_quota_windows_do_not_collide_at_midnight(database, monkeypatch):
    storage, _, alice, _ = database
    monkeypatch.setattr(
        "app.services.storage.mcp_writes.utc_now", lambda: datetime(2026, 2, 2, 23, 59, 50)
    )
    assert storage.write_mcp_note(
        alice,
        "create",
        idempotency_key="midnight-write-key-01",
        fingerprint_key=WRITE_KEY,
        patch={"title": "Midnight", "content": "Midnight", "folder_path": "inbox"},
    ).changed
    with storage.engine.connect() as connection:
        assert set(
            connection.scalars(
                select(MCPWriteCounter.action).where(MCPWriteCounter.user_id == alice)
            )
        ) == {"create:minute", "create:day", "audit:minute", "audit:day"}


def test_expired_credentials_and_receipts_are_pruned(database, monkeypatch):
    storage, _, alice, bob = database
    created_at = datetime(2026, 1, 1)
    now = created_at
    monkeypatch.setattr("app.services.storage.mcp.utc_now", lambda: now)
    monkeypatch.setattr("app.services.storage.mcp_audit.utc_now", lambda: now)
    monkeypatch.setattr("app.services.storage.mcp_writes.utc_now", lambda: now)
    monkeypatch.setattr("app.services.storage.account.utc_now", lambda: now)
    _, token = issue(storage, alice, ["notes:create"])
    storage.write_mcp_note(
        alice,
        "create",
        idempotency_key="retention-window-key",
        fingerprint_key=WRITE_KEY,
        patch={"title": "Retention", "content": "Retention", "folder_path": "inbox"},
    )
    storage.purge_user_data(bob)
    cursor = storage.list_mcp_audit_events(alice, limit=1).next_cursor
    assert cursor is not None

    now = created_at + timedelta(days=31)
    assert not storage.list_mcp_audit_events(alice, limit=10).events
    with pytest.raises(InvalidAuditCursorError):
        storage.list_mcp_audit_events(alice, limit=1, cursor=cursor)
    storage.prune_mcp_records()
    storage.prune_mcp_audit_events()
    assert storage.resolve_mcp_token(token, digest_key=DIGEST_KEY, resource=RESOURCE) is None
    assert len(storage.list_mcp_tokens(alice)) == 1
    with storage.engine.connect() as connection:
        for table in (MCPWriteOperation, MCPWriteCounter, MCPAuditEvent):
            assert (
                connection.scalar(
                    select(func.count()).select_from(table).where(table.user_id == alice)
                )
                == 0
            )

    now = created_at + timedelta(days=121)
    with monkeypatch.context() as patch:

        def fail_audit_cleanup(*args, **kwargs):
            raise SQLAlchemyError("Audit cleanup unavailable")

        patch.setattr("app.services.storage.mcp_audit.delete", fail_audit_cleanup)
        with pytest.raises(SQLAlchemyError, match="Audit cleanup unavailable"):
            storage.prune_mcp_audit_events()
        storage.prune_mcp_records()
    assert storage.list_mcp_tokens(alice) == []
    assert storage.mcp_account_deleted(bob)
    storage.confirm_mcp_account_deletion(bob)
    now += timedelta(days=121)
    storage.prune_mcp_records()
    assert not storage.mcp_account_deleted(bob)


def test_embedding_lease_does_not_overwrite_newer_note(database):
    storage, _, alice, _ = database
    note = storage.write_mcp_note(
        alice,
        "create",
        idempotency_key="embedding-create-key",
        fingerprint_key=WRITE_KEY,
        patch={"title": "Before", "content": "Before", "folder_path": "inbox"},
    )
    first = storage.claim_note_embedding_job()
    assert first and first.note_id == note.id
    storage.write_mcp_note(
        alice,
        "update",
        idempotency_key="embedding-update-key",
        fingerprint_key=WRITE_KEY,
        note_id=note.id,
        expected_version=1,
        patch={"content": "After"},
    )
    value = (vector_to_pg_literal if storage.dialect == "postgresql" else vector_to_json)(
        [0.01] * 1536
    )
    storage.finish_note_embedding_job(alice, first, model="test", value=value, succeeded=True)
    assert storage.get_note_embedding(alice, note.id, "test") is None
    new = storage.claim_note_embedding_job()
    assert new and new.content_hash != first.content_hash
    storage.finish_note_embedding_job(alice, new, model="test", value=value, succeeded=True)
    assert storage.get_note_embedding(alice, note.id, "test")["content_hash"] == new.content_hash


def test_flask_token_management_requires_recent_clerk_session(database, monkeypatch):
    storage, _, alice, bob = database
    monkeypatch.setenv("MCP_RESOURCE_URL", RESOURCE)
    monkeypatch.setenv("MCP_TOKEN_DIGEST_KEY", DIGEST_KEY)
    monkeypatch.setenv("MCP_TOKEN_ISSUANCE_ENABLED", "1")
    monkeypatch.setenv("MCP_ALLOWED_SUBJECTS", alice)
    flask_app = create_app(services=SimpleNamespace(storage=storage), testing=True)
    claims = {"sub": alice, "v": 2, "sid": "sess_test", "fva": [11, -1]}
    monkeypatch.setattr(
        "app.auth.verify_clerk_token", lambda value: claims if value == "web-session" else None
    )
    client = flask_app.test_client()
    web = {"Authorization": "Bearer web-session"}
    response = client.post(TOKEN_PATH, json={"label": "My CLI"}, headers=web)
    assert (
        response.status_code == 403
        and response.json["clerk_error"]["reason"] == "reverification-error"
    )
    claims["fva"] = [0, -1]
    response = client.post(TOKEN_PATH, json={"label": "My CLI"}, headers=web)
    assert response.status_code == 201 and response.headers["Cache-Control"] == "no-store"
    secret, token = response.json["secret"], response.json["token"]
    assert token["scopes"] == ["notes:read"]
    assert storage.resolve_mcp_token(secret, digest_key=DIGEST_KEY, resource=RESOURCE)
    assert (
        storage.resolve_mcp_token(secret, digest_key=DIGEST_KEY, resource="https://other.test/mcp")
        is None
    )
    listed = client.get(TOKEN_PATH, headers=web)
    assert listed.json["tokens"][0]["id"] == token["id"]
    assert secret not in listed.get_data(as_text=True)
    assert client.get(TOKEN_PATH, headers={"Authorization": f"Bearer {secret}"}).status_code == 401
    assert (
        client.delete(f"{TOKEN_PATH}/{token['id']}", headers={"X-Test-User-Id": bob}).status_code
        == 404
    )
    monkeypatch.setenv("MCP_TOKEN_ISSUANCE_ENABLED", "0")
    assert client.delete(f"{TOKEN_PATH}/{token['id']}", headers=web).status_code == 204
    assert storage.resolve_mcp_token(secret, digest_key=DIGEST_KEY, resource=RESOURCE) is None


def test_audit_history_pages_equal_timestamps_and_protects_account_data(
    database, gateway, monkeypatch
):
    storage, _, alice, bob = database
    timestamp = datetime.now(UTC).replace(tzinfo=None)
    monkeypatch.setattr("app.services.storage.mcp.utc_now", lambda: timestamp)
    monkeypatch.setattr("app.services.storage.mcp_writes.utc_now", lambda: timestamp)
    info, secret = issue(storage, alice, ["notes:create"])
    arguments = {"content": "Private audit test content", "idempotency_key": "audit-event-test-key"}
    create = call(gateway, secret, "create_note", **arguments)
    note_id = result(create)["id"]
    replay = call(gateway, secret, "create_note", **arguments)
    assert result(replay)["replayed"]
    assert storage.revoke_mcp_tokens(alice, info.id)
    assert storage.revoke_mcp_tokens(alice, info.id)

    client = create_app(services=SimpleNamespace(storage=storage), testing=True).test_client()
    web = {"X-Test-User-Id": alice}
    assert client.get(AUDIT_PATH).status_code == 401
    assert client.get(AUDIT_PATH, headers={"Authorization": f"Bearer {secret}"}).status_code == 401
    assert client.get(f"{AUDIT_PATH}?limit=101", headers=web).status_code == 400
    first = client.get(f"{AUDIT_PATH}?limit=2", headers=web)
    assert first.status_code == 200 and first.headers["Cache-Control"] == "no-store"
    cursor = first.json["next_cursor"]
    other = {"X-Test-User-Id": bob}
    assert client.get(AUDIT_PATH, headers=other).json["events"] == []
    assert client.get(f"{AUDIT_PATH}?cursor={cursor}", headers=other).status_code == 400
    next_page = client.get(f"{AUDIT_PATH}?limit=2&cursor={cursor}", headers=web)
    assert next_page.status_code == 200 and next_page.json["next_cursor"] is None
    entries = first.json["events"] + next_page.json["events"]
    assert len({entry["id"] for entry in entries}) == 4
    assert len({entry["occurred_at"] for entry in entries}) == 1
    assert {entry["credential_id"] for entry in entries} == {info.id}
    assert {(e["action"], e["outcome"], e["note_id"], e["request_id"]) for e in entries} == {
        ("issue_token", "succeeded", None, None),
        ("create", "changed", note_id, create.headers["X-Request-ID"]),
        ("create", "replayed", note_id, replay.headers["X-Request-ID"]),
        ("revoke_token", "succeeded", None, None),
    }
    for response in (first, next_page):
        assert secret not in response.text
        assert all(value not in response.text for value in arguments.values())


def test_flask_mint_requires_enrollment_but_preserves_revocation(database, monkeypatch):
    storage, _, alice, bob = database
    monkeypatch.setenv("MCP_RESOURCE_URL", RESOURCE)
    monkeypatch.setenv("MCP_TOKEN_DIGEST_KEY", DIGEST_KEY)
    monkeypatch.setenv("MCP_TOKEN_ISSUANCE_ENABLED", "1")
    monkeypatch.delenv("MCP_ALLOWED_SUBJECTS", raising=False)
    monkeypatch.setattr(
        "app.auth.verify_clerk_token",
        lambda _: {"sub": bob, "v": 2, "sid": "sess_test", "fva": [0, -1]},
    )
    prior, secret = issue(storage, bob, ["notes:read"])
    client = create_app(services=SimpleNamespace(storage=storage), testing=True).test_client()
    web = {"Authorization": "Bearer web-session"}

    assert client.post(TOKEN_PATH, json={"label": "No enrollment"}, headers=web).status_code == 403
    monkeypatch.setenv("MCP_ALLOWED_SUBJECTS", alice)
    assert client.post(TOKEN_PATH, json={"label": "Outside pilot"}, headers=web).status_code == 403
    listed = client.get(TOKEN_PATH, headers=web).json
    assert listed["can_create"] is False
    assert [token["id"] for token in listed["tokens"]] == [prior.id]
    assert client.delete(f"{TOKEN_PATH}/{prior.id}", headers=web).status_code == 204
    assert storage.resolve_mcp_token(secret, digest_key=DIGEST_KEY, resource=RESOURCE) is None
