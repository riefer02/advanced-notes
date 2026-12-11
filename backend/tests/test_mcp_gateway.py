"""Exercise both MCP transports against a running ASGI server."""

from __future__ import annotations

import os
import socket
import time
from datetime import datetime
from threading import Thread
from uuid import uuid4

import pytest
import requests
import uvicorn
from mcp.server.auth.provider import AccessToken
from sqlalchemy import text, update
from sqlalchemy.exc import ProgrammingError

from app.database import Note, create_engine_for_url
from app.mcp_gateway import GatewaySettings, create_gateway
from app.mcp_gateway.server import VerifierUnavailableError
from app.models import NoteMetadata
from app.services.storage import NoteStorage

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
ORIGIN = "https://inspector.example.test"
ISSUER = "https://clerk.example.test"


class TestVerifier:
    __test__ = False

    def __init__(self, resource, alice, bob):
        self.resource = resource
        self.alice = alice
        self.bob = bob
        self.calls = []

    async def verify_token(self, token):
        self.calls.append(token)
        if token == "outage":
            raise VerifierUnavailableError()
        if token not in {"alice", "bob", "write", "expired", "wrong-resource"}:
            return None
        return AccessToken(
            token=token,
            client_id="test-client",
            subject=self.bob if token == "bob" else self.alice,
            resource=f"{self.resource}/other" if token == "wrong-resource" else self.resource,
            scopes=["notes:create"] if token == "write" else ["notes:read"],
            expires_at=1 if token == "expired" else int(time.time()) + 120,
        )


@pytest.fixture
def database(tmp_path):
    owner_url = os.getenv("MCP_TEST_DB_OWNER_URL")
    runtime_url = os.getenv("MCP_TEST_DB_RUNTIME_URL")
    if owner_url or runtime_url:
        if not owner_url or not runtime_url or owner_url == runtime_url:
            pytest.fail("Configure separate PostgreSQL test owner and runtime URLs.")
    else:
        owner_url = runtime_url = f"sqlite:///{tmp_path / 'gateway.db'}"
    storage = NoteStorage(database_url=owner_url)
    suffix = uuid4().hex
    alice, bob = f"mcp-test-alice-{suffix}", f"mcp-test-bob-{suffix}"
    try:
        yield storage, runtime_url, alice, bob
    finally:
        if storage.dialect == "postgresql":
            storage.purge_user_data(alice)
            storage.purge_user_data(bob)
        storage.engine.dispose()


@pytest.fixture
def gateway(database, request):
    storage, database_url, alice, bob = database
    overrides = getattr(request, "param", None) or {}

    def save(user_id, title, content="body"):
        return storage.save_note(
            user_id, content, NoteMetadata(title=title, folder_path="inbox", source="manual")
        )

    marker = "\x00" if storage.dialect == "sqlite" else "\ufffd"
    first = save(alice, "first", f"🙂é{marker}abc" * 20_000)
    second = save(alice, "second", "")
    archived = save(alice, "archived")
    trashed = save(alice, "trashed")
    foreign = save(bob, "foreign")
    storage.set_note_archived(alice, archived, True)
    storage.delete_note(alice, trashed)
    with storage.engine.begin() as connection:
        connection.execute(
            update(Note)
            .where(Note.user_id == alice, Note.id.in_([first, second]))
            .values(created_at=datetime(2026, 1, 1))
        )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        root = f"http://127.0.0.1:{listener.getsockname()[1]}"
        verifier = TestVerifier(f"{root}/mcp", alice, bob)
        app = create_gateway(
            GatewaySettings(
                f"{root}/mcp",
                ISSUER,
                "https://chisos.example.test",
                allowed_origins=(ORIGIN,),
                max_body_bytes=2048,
                **overrides,
            ),
            database_url=database_url,
            cursor_signing_key="test-only-cursor-signing-key".ljust(32, "-"),
            verifier=verifier,
        )
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            timeout = time.monotonic() + 5
            while thread.is_alive() and not server.started and time.monotonic() < timeout:
                time.sleep(0.01)
            assert server.started
            with requests.Session() as session:
                session.trust_env = False
                yield session, root, verifier, (first, second, archived, trashed, foreign)
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


def test_postgres_read_role_permissions(database):
    storage, url, _, _ = database
    if storage.dialect != "postgresql":
        pytest.skip("PostgreSQL read role is checked in the PostgreSQL job.")

    engine = create_engine_for_url(url)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT id FROM notes LIMIT 0")).all() == []
        for statement in (
            "SELECT user_id FROM user_profiles LIMIT 0",
            "SELECT id FROM audio_clips LIMIT 0",
            "UPDATE notes SET title = title WHERE false",
            "CREATE TABLE public.mcp_grant_probe (id int)",
        ):
            with engine.connect() as connection, pytest.raises(ProgrammingError) as exc:
                connection.execute(text(statement))
            assert exc.value.orig.pgcode == "42501"
    finally:
        engine.dispose()


def rpc(gateway, method, params=None, *, token="alice", version=MODERN):
    session, root, _, _ = gateway
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": version,
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if version == MODERN:
        headers["Mcp-Method"] = method
        body["params"] = {
            **(params or {}),
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": version,
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        }
        if method == "tools/call":
            headers["Mcp-Name"] = params["name"]
    elif params is not None:
        body["params"] = params
    return session.post(f"{root}/mcp", headers=headers, json=body, timeout=5)


def call(gateway, name, arguments=None, **kwargs):
    return rpc(gateway, "tools/call", {"name": name, "arguments": arguments or {}}, **kwargs)


def structured(response):
    assert response.status_code == 200, response.text
    return response.json()["result"]["structuredContent"]


@pytest.mark.parametrize(
    "gateway",
    [{"requests_per_second": 0.01, "requests_per_burst": 1}],
    indirect=True,
)
def test_rate_limit_is_per_subject(gateway):
    """A burst is spent per account, and a second account keeps its own budget."""
    assert rpc(gateway, "tools/list", token="alice").status_code == 200

    limited = rpc(gateway, "tools/list", token="alice")
    assert limited.status_code == 429
    assert limited.headers["Retry-After"].isdigit()
    assert limited.headers["Cache-Control"] == "no-store"
    assert limited.json() == {"error": "rate_limited"}

    assert rpc(gateway, "tools/list", token="bob").status_code == 200


@pytest.mark.parametrize(
    "gateway",
    [{"global_requests_per_second": 0.01, "global_requests_per_burst": 1}],
    indirect=True,
)
def test_global_rate_limit_covers_unauthenticated(gateway):
    """The process-wide bucket protects traffic that never reaches a subject."""
    assert rpc(gateway, "tools/list", token=None).status_code == 401

    limited = rpc(gateway, "tools/list", token=None)
    assert limited.status_code == 429
    assert limited.json() == {"error": "rate_limited"}


@pytest.mark.parametrize("version", [MODERN, LEGACY])
def test_discovery_and_owned_read(gateway, version):
    _, _, verifier, (first, _, _, _, _) = gateway
    if version == MODERN:
        response = rpc(gateway, "server/discover", version=version)
        assert response.status_code == 200, response.text
        assert "capabilities" in response.json()["result"]
    else:
        response = rpc(
            gateway,
            "initialize",
            {
                "protocolVersion": version,
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
            version=version,
        )
        assert response.json()["result"]["protocolVersion"] == LEGACY

    response = rpc(gateway, "tools/list", token="write", version=version)
    tools = response.json()["result"]["tools"]
    assert {tool["name"] for tool in tools} == {"get_note", "list_notes"}
    assert all(tool["inputSchema"]["additionalProperties"] is False for tool in tools)
    assert all("outputSchema" in tool for tool in tools)

    response = call(gateway, "get_note", {"note_id": first, "max_chars": 4}, version=version)
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Request-ID"]
    note = structured(response)
    assert note["content"] == "🙂é�a"
    assert note["next_offset_chars"] == 4
    assert note["content_length_chars"] == 120_000
    assert note["created_at"].endswith("Z")
    assert note["url"] == f"https://chisos.example.test/notes?note={first}"
    assert "user_id" not in note
    assert verifier.calls == ["alice", "write", "alice"]


def test_auth_boundary_and_metadata(gateway):
    session, root, verifier, _ = gateway
    assert session.get(f"{root}/healthz", timeout=5).status_code == 200
    assert session.get(f"{root}/readyz", timeout=5).status_code == 200
    metadata = session.get(f"{root}/.well-known/oauth-protected-resource/mcp", timeout=5).json()
    assert metadata["authorization_servers"] == [ISSUER]
    assert metadata["resource"] == f"{root}/mcp"
    assert metadata["scopes_supported"] == ["notes:read"]
    assert not verifier.calls

    for token in (None, "invalid", "expired", "wrong-resource"):
        response = rpc(gateway, "tools/list", token=token)
        assert response.status_code == 401
        assert 'resource_metadata="' in response.headers["WWW-Authenticate"]
    response = call(gateway, "list_notes", token="write")
    assert response.status_code == 403
    assert 'scope="notes:read"' in response.headers["WWW-Authenticate"]
    assert call(gateway, "list_notes", token="outage").status_code == 503
    assert (
        session.post(f"{root}/mcp", headers={"X-Test-User-Id": "alice"}, timeout=5).status_code
        == 401
    )


def test_visibility_and_cursor_binding(gateway):
    _, _, _, (first, second, archived, trashed, foreign) = gateway
    page = structured(call(gateway, "list_notes", {"limit": 1}))
    assert len(page["notes"]) == 1
    assert set(page["notes"][0]).isdisjoint({"content", "summary", "tags", "user_id"})
    assert page["notes"][0]["id"] == max(first, second)
    cursor = page["next_cursor"]
    assert cursor
    next_page = structured(call(gateway, "list_notes", {"limit": 1, "cursor": cursor}))
    assert next_page["notes"][0]["id"] == min(first, second)
    assert next_page["next_cursor"] is None
    for response in (
        call(gateway, "list_notes", {"cursor": cursor}, token="bob"),
        call(gateway, "list_notes", {"cursor": cursor, "view": "trash"}),
        call(gateway, "list_notes", {"cursor": "x" + cursor}),
    ):
        assert structured(response)["code"] == "invalid_cursor"
    for view, note_id in (("archived", archived), ("trash", trashed)):
        assert structured(call(gateway, "list_notes", {"view": view}))["notes"][0]["id"] == note_id
        assert structured(call(gateway, "get_note", {"note_id": note_id}))["id"] == note_id
    assert structured(call(gateway, "get_note", {"note_id": foreign})) == structured(
        call(gateway, "get_note", {"note_id": "missing"})
    )
    assert structured(call(gateway, "list_notes", {"view": "trash"}, token="bob")) == {
        "notes": [],
        "next_cursor": None,
    }


def test_chunk_version_and_strict_fields(gateway):
    _, _, _, (first, second, _, _, _) = gateway
    assert structured(call(gateway, "get_note", {"note_id": second}))["content"] == ""
    assert (
        structured(
            call(
                gateway,
                "get_note",
                {"note_id": first, "offset_chars": 120_000, "expected_version": 1},
            )
        )["next_offset_chars"]
        is None
    )
    for arguments in (
        {"note_id": first, "offset_chars": 1},
        {"note_id": first, "offset_chars": 120_001, "expected_version": 1},
        {"note_id": first, "user_id": "bob"},
        {"note_id": first, "max_chars": "1"},
    ):
        response = call(gateway, "get_note", arguments)
        assert response.json()["result"]["isError"] is True
        assert structured(response)["code"] == "validation_error"
    response = call(
        gateway, "get_note", {"note_id": first, "offset_chars": 1, "expected_version": 2}
    )
    assert structured(response)["code"] == "version_conflict"
    assert structured(response)["current_version"] == 1


def test_transport_guards(gateway):
    session, root, verifier, _ = gateway
    url = f"{root}/mcp"
    headers = {"Authorization": "Bearer alice", "Content-Type": "application/json"}
    assert session.get(url, headers=headers, timeout=5).status_code == 405
    assert session.delete(url, headers=headers, timeout=5).status_code == 405
    assert (
        session.post(f"{url}/", headers=headers, timeout=5, allow_redirects=False).status_code
        == 404
    )
    assert (
        session.post(url, headers={**headers, "Host": "rebind.test"}, timeout=5).status_code == 421
    )
    assert (
        session.post(
            url, headers={**headers, "Origin": "https://other.test"}, timeout=5
        ).status_code
        == 403
    )
    assert (
        session.post(url, headers={**headers, "Content-Encoding": "gzip"}, timeout=5).status_code
        == 415
    )
    assert (
        session.post(url, headers=headers, data=iter([b"x" * 1200] * 2), timeout=5).status_code
        == 413
    )
    assert session.post(url, headers=headers, json=[], timeout=5).status_code == 400
    before_preflight = len(verifier.calls)
    preflight = session.options(
        url,
        timeout=5,
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, MCP-Protocol-Version",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert len(verifier.calls) == before_preflight
    unauthorized = session.post(url, headers={"Origin": ORIGIN}, timeout=5)
    assert unauthorized.status_code == 401
    assert unauthorized.headers["Access-Control-Allow-Origin"] == ORIGIN
