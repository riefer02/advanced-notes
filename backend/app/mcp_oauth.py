"""Private, uncached verification of Clerk's opaque MCP access tokens."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import time

import requests
from flask import Flask, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from .services.mcp import NOTE_SCOPES, validate_resource
from .services.rate_limit import SlidingWindowLimiter

VERIFY_PATH = "/internal/mcp/verify"
CLERK_VERIFY_URL = "https://api.clerk.com/v1/oauth_applications/access_tokens/verify"
OPAQUE_TOKEN = re.compile(r"oat_[A-Za-z0-9_-]{16,1024}", re.ASCII)
_SIGNATURE = re.compile(r"([0-9]{1,12})\.([a-f0-9]{64})", re.ASCII)
_CLOCK_WINDOW = 30
_CLERK_TIMEOUT = (2, 4)


def validate_gateway_auth_settings(resource_url: str, service_secret: str) -> None:
    validate_resource(resource_url)
    if len(service_secret.encode()) < 32:
        raise ValueError("MCP_INTERNAL_VERIFY_SECRET must contain at least 32 bytes.")


def sign_verifier_request(secret: str, token: str, timestamp: int) -> str:
    digest = hmac.new(
        secret.encode(), f"{VERIFY_PATH}\n{timestamp}\n{token}".encode(), hashlib.sha256
    )
    return f"{timestamp}.{digest.hexdigest()}"


class ClerkUnavailableError(Exception):
    """Clerk could not verify the credential; ask the client to retry."""


def verify_clerk_oauth(
    token: str, *, clerk_secret: str, resource: str, client_ids: frozenset[str]
) -> dict | None:
    if not OPAQUE_TOKEN.fullmatch(token):
        return None
    try:
        response = requests.post(
            CLERK_VERIFY_URL,
            json={"access_token": token},
            headers={"Authorization": f"Bearer {clerk_secret}"},
            timeout=_CLERK_TIMEOUT,
            allow_redirects=False,
        )
        payload = response.json()
    except (requests.RequestException, ValueError):
        raise ClerkUnavailableError() from None

    if not isinstance(payload, dict):
        raise ClerkUnavailableError()
    errors = payload.get("errors")
    if (
        response.status_code == 404
        and isinstance(errors, list)
        and any(
            isinstance(error, dict) and error.get("code") == "oauth_access_token_not_found"
            for error in errors
        )
    ):
        return None
    if response.status_code != 200:
        raise ClerkUnavailableError()
    if payload.get("active") is False:
        return None
    if payload.get("object") != "clerk_idp_oauth_access_token":
        raise ClerkUnavailableError()

    subject = payload.get("subject")
    client_id = payload.get("client_id")
    scopes = payload.get("scopes")
    aud = payload.get("aud")
    expires_at = payload.get("expiration")
    if (
        payload.get("revoked") is not False
        or payload.get("expired") is not False
        or not isinstance(subject, str)
        or not subject.startswith("user_")
        or not isinstance(client_id, str)
        or client_id not in client_ids
        or not isinstance(aud, list)
        or resource not in aud
        or not isinstance(scopes, list)
        or type(expires_at) is not int
        or expires_at <= time.time()
    ):
        return None
    return {
        "subject": subject,
        "client_id": client_id,
        "resource": resource,
        "scopes": [scope for scope in NOTE_SCOPES if scope in scopes],
        "expires_at": expires_at,
    }


def register_private_verifier(
    app: Flask, *, resource: str, clerk_secret: str, service_secret: str, client_ids: frozenset[str]
) -> None:
    """Register the opt-in private route on the existing Flask service."""
    validate_gateway_auth_settings(resource, service_secret)
    if not clerk_secret or not client_ids:
        raise ValueError(
            "The MCP verifier requires a Clerk secret and an explicit OAuth client allowlist."
        )
    limiter = SlidingWindowLimiter(limit=120, window_seconds=60)

    @app.post(VERIFY_PATH)
    def mcp_verify():
        request.max_content_length = 2048
        signature = request.headers.get("X-Chisos-MCP-Signature", "")
        match = _SIGNATURE.fullmatch(signature)
        if match is None or abs(int(match[1]) - time.time()) > _CLOCK_WINDOW:
            return jsonify(error="unauthorized"), 401
        try:
            data = request.get_json(silent=True)
        except RequestEntityTooLarge:
            return jsonify(error="body_too_large"), 413
        token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not OPAQUE_TOKEN.fullmatch(token):
            return jsonify(error="unauthorized"), 401
        expected = sign_verifier_request(service_secret, token, int(match[1]))
        if not hmac.compare_digest(signature, expected):
            return jsonify(error="unauthorized"), 401
        if not limiter.allow("mcp"):
            return jsonify(error="verification_unavailable"), 503
        try:
            result = verify_clerk_oauth(
                token, clerk_secret=clerk_secret, resource=resource, client_ids=client_ids
            )
        except ClerkUnavailableError:
            return jsonify(error="verification_unavailable"), 503
        if result is None:
            return jsonify(error="invalid_token"), 401, {"Cache-Control": "no-store"}
        return jsonify(result), 200, {"Cache-Control": "no-store"}


def configure_private_verifier(app: Flask) -> None:
    """Share verifier settings between the app and the isolated staging service."""
    if os.getenv("MCP_PRIVATE_VERIFIER_ENABLED") == "1":
        register_private_verifier(
            app,
            resource=os.environ["MCP_RESOURCE_URL"],
            clerk_secret=os.environ["CLERK_SECRET_KEY"],
            service_secret=os.environ["MCP_INTERNAL_VERIFY_SECRET"],
            client_ids=frozenset(os.environ.get("MCP_OAUTH_CLIENT_IDS", "").split()),
        )


def create_private_verifier_app() -> Flask:
    """Run the private verifier independently in an isolated environment."""
    app = Flask(__name__)
    configure_private_verifier(app)

    @app.get("/healthz")
    def health():
        return jsonify(status="ok")

    return app
