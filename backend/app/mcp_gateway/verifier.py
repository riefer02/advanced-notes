"""Connect the public MCP service to the app's private verification route."""

from __future__ import annotations

import time
from functools import partial
from urllib.parse import urlsplit

import requests
from anyio import CapacityLimiter, to_thread
from mcp.server.auth.provider import AccessToken
from pydantic import BaseModel, ConfigDict, ValidationError

from ..mcp_oauth import (
    OPAQUE_TOKEN,
    VERIFY_PATH,
    sign_verifier_request,
    validate_gateway_auth_settings,
)
from .auth import VerifierUnavailableError


class VerifiedGrant(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    subject: str
    client_id: str
    scopes: list[str]
    resource: str
    expires_at: int


class PrivateClerkVerifier:
    def __init__(self, url: str, secret: str, resource: str) -> None:
        validate_gateway_auth_settings(resource, secret)
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if (
            not host
            or parsed.username is not None
            or url != f"{parsed.scheme}://{parsed.netloc}{VERIFY_PATH}"
            or not (
                parsed.scheme == "https"
                or (
                    parsed.scheme == "http"
                    and (
                        host.endswith(".railway.internal")
                        or host in {"localhost", "127.0.0.1", "::1"}
                    )
                )
            )
        ):
            raise ValueError(
                "Use the private MCP verification URL, with HTTPS outside Railway or loopback."
            )
        self.url, self.secret, self.resource = url, secret, resource
        self.workers = CapacityLimiter(4)

    async def verify_token(self, token: str) -> AccessToken | None:
        if not OPAQUE_TOKEN.fullmatch(token):
            return None
        return await to_thread.run_sync(partial(self._verify, token), limiter=self.workers)

    def _verify(self, token: str) -> AccessToken | None:
        signature = sign_verifier_request(self.secret, token, int(time.time()))
        try:
            with requests.Session() as client:
                client.trust_env = False
                response = client.post(
                    self.url,
                    json={"access_token": token},
                    headers={"X-Chisos-MCP-Signature": signature},
                    timeout=(2, 8),
                    allow_redirects=False,
                )
            data = response.json()
            if response.status_code == 401 and data == {"error": "invalid_token"}:
                return None
            if response.status_code != 200:
                raise VerifierUnavailableError()
            grant = VerifiedGrant.model_validate(data)
        except (requests.RequestException, ValidationError, ValueError):
            raise VerifierUnavailableError() from None
        if grant.resource != self.resource:
            return None
        return AccessToken(token=token, **grant.model_dump())
