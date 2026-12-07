from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
import requests
from flask import Flask
from starlette.testclient import TestClient

from app import mcp_oauth
from app.mcp_gateway.__main__ import create_from_environment
from app.mcp_gateway.server import VerifierUnavailableError
from app.mcp_gateway.verifier import PrivateClerkVerifier
from app.mcp_oauth import VERIFY_PATH, register_private_verifier, sign_verifier_request

RESOURCE = "https://mcp.example.test/mcp"
INTERNAL = f"http://backend.railway.internal:8000{VERIFY_PATH}"
SECRET = "synthetic-shared-verifier-secret".ljust(32, "-")
OPAQUE = "oat_" + "0" * 48
VERIFICATION_TIME = 1_800_000_000


@pytest.fixture
def verifier_app():
    app = Flask(__name__)
    register_private_verifier(
        app,
        resource=RESOURCE,
        clerk_secret="test-secret",
        service_secret=SECRET,
        client_ids=frozenset({"client_test"}),
    )
    return app


def signed_headers(timestamp=None, token=OPAQUE):
    signature = sign_verifier_request(SECRET, token, timestamp or int(time.time()))
    return {"X-Chisos-MCP-Signature": signature}


class ProviderResponse:
    def __init__(self, status_code, data):
        self.status_code = status_code
        self.data = data

    def json(self):
        return self.data


def clerk_grant(**overrides):
    return {
        "object": "clerk_idp_oauth_access_token",
        "subject": "user_test",
        "client_id": "client_test",
        "scopes": ["notes:read", "offline_access"],
        "revoked": False,
        "expired": False,
        "aud": [RESOURCE],
        "expiration": VERIFICATION_TIME + 60,
        **overrides,
    }


def test_private_route_requires_current_signature(monkeypatch, verifier_app):
    def unexpected(*args, **kwargs):
        pytest.fail("Unsigned or malformed requests must not reach Clerk.")

    monkeypatch.setattr(requests, "post", unexpected)
    client = verifier_app.test_client()
    for headers in ({}, signed_headers(int(time.time()) - 90), signed_headers(token=OPAQUE + "1")):
        assert (
            client.post(VERIFY_PATH, json={"access_token": OPAQUE}, headers=headers).status_code
            == 401
        )
    opaque_jwt = "eyJhbGciOiJSUzI1NiJ9.e30.sig"
    assert (
        client.post(
            VERIFY_PATH, json={"access_token": opaque_jwt}, headers=signed_headers(token=opaque_jwt)
        ).status_code
        == 401
    )


@pytest.mark.parametrize(
    ("status", "data", "expected"),
    [
        (200, clerk_grant(), 200),
        (200, clerk_grant(aud=["https://other.example.test/mcp"]), 401),
        (200, clerk_grant(aud=None), 401),
        (200, clerk_grant(revoked=True), 401),
        (200, clerk_grant(expired=True), 401),
        (200, clerk_grant(expiration=VERIFICATION_TIME), 401),
        (200, clerk_grant(client_id="other"), 401),
        (404, {"errors": [{"code": "oauth_access_token_not_found"}]}, 401),
        (429, {"errors": []}, 503),
        (401, {"errors": []}, 503),
    ],
)
def test_clerk_verification_response(monkeypatch, verifier_app, status, data, expected):
    calls = []

    def clerk_post(url, **kwargs):
        calls.append((url, kwargs))
        return ProviderResponse(status, data)

    monkeypatch.setattr(requests, "post", clerk_post)
    monkeypatch.setattr(mcp_oauth, "time", SimpleNamespace(time=lambda: VERIFICATION_TIME))
    response = verifier_app.test_client().post(
        VERIFY_PATH, json={"access_token": OPAQUE}, headers=signed_headers(VERIFICATION_TIME)
    )
    assert response.status_code == expected
    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False
    assert OPAQUE not in response.get_data(as_text=True)
    if expected == 200:
        assert response.json == {
            "subject": "user_test",
            "client_id": "client_test",
            "scopes": ["notes:read"],
            "resource": RESOURCE,
            "expires_at": data["expiration"],
        }


@pytest.mark.anyio
async def test_gateway_client_does_not_cache_an_opaque_grant(monkeypatch):
    results = iter(
        [
            ProviderResponse(
                200,
                {
                    "subject": "user_test",
                    "client_id": "client_test",
                    "scopes": ["notes:read"],
                    "resource": RESOURCE,
                    "expires_at": int(time.time()) + 60,
                },
            ),
            ProviderResponse(401, {"error": "invalid_token"}),
            ProviderResponse(503, {"error": "verification_unavailable"}),
        ]
    )

    def internal_post(session, url, *, json, headers, timeout, allow_redirects):
        assert not session.trust_env
        assert url == INTERNAL
        assert json == {"access_token": OPAQUE}
        assert "Authorization" not in headers
        assert "X-Chisos-MCP-Signature" in headers
        assert not allow_redirects
        return next(results)

    monkeypatch.setattr(requests.Session, "post", internal_post)
    verifier = PrivateClerkVerifier(INTERNAL, SECRET, RESOURCE)
    assert await verifier.verify_token("chisos_pat_not-for-clerk") is None
    grant = await verifier.verify_token(OPAQUE)
    assert grant is not None and grant.subject == "user_test"
    assert await verifier.verify_token(OPAQUE) is None
    with pytest.raises(VerifierUnavailableError):
        await verifier.verify_token(OPAQUE)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_deployment_defaults_to_disabled(monkeypatch):
    monkeypatch.delenv("MCP_GATEWAY_ENABLED", raising=False)
    with TestClient(create_from_environment()) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503
        assert client.post("/mcp").status_code == 404
