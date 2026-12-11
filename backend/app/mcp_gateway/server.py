"""The gateway owns MCP framing. A verifier owns credential validation."""

from __future__ import annotations

import json
import re
import time
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from urllib.parse import urlsplit
from uuid import uuid4

from anyio import CapacityLimiter, to_thread
from mcp.server import MCPServer
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecurityMiddleware, TransportSecuritySettings
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..services.mcp import validate_resource
from ..services.storage import NoteStorage
from .auth import GatewayVerifier, VerifierUnavailableError, mcp_request_id
from .ratelimit import GlobalRateLimiter, SubjectRateLimiter
from .tools import read_tools
from .write_tools import write_tools

_MCP_PATH = "/mcp"
_METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
_MAX_BODY_BYTES = 3 * 1024 * 1024
_BEARER = re.compile(r"Bearer ([A-Za-z0-9._~+/-]{1,4096}={0,2})", re.IGNORECASE | re.ASCII)


@dataclass(frozen=True)
class GatewaySettings:
    resource_url: str
    clerk_issuer: str
    web_origin: str
    allowed_origins: tuple[str, ...] = ()
    max_body_bytes: int = _MAX_BODY_BYTES
    allowed_subjects: frozenset[str] | None = None
    requests_per_second: float = 8.0
    requests_per_burst: int = 16
    global_requests_per_second: float = 20.0
    global_requests_per_burst: int = 40

    def __post_init__(self) -> None:
        validate_resource(self.resource_url)
        for url in (self.clerk_issuer, self.web_origin):
            parsed = urlsplit(url)
            if (
                parsed.hostname is None
                or parsed.username is not None
                or url != f"{parsed.scheme}://{parsed.netloc}"
                or (
                    parsed.scheme != "https"
                    and not (
                        parsed.scheme == "http"
                        and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                    )
                )
            ):
                raise ValueError("Use canonical HTTPS URLs, or HTTP on loopback for development.")
        if self.max_body_bytes < 1:
            raise ValueError("The MCP body limit must be positive.")
        if self.requests_per_second <= 0:
            raise ValueError("The MCP request rate must be positive.")
        if self.requests_per_burst < 1:
            raise ValueError("The MCP request burst must be at least one.")
        if self.global_requests_per_second <= 0:
            raise ValueError("The MCP global rate must be positive.")
        if self.global_requests_per_burst < 1:
            raise ValueError("The MCP global burst must be at least one.")


class _RequestTokenVerifier:
    def __init__(self) -> None:
        self.current: ContextVar[AccessToken | None] = ContextVar(
            "mcp_verified_token", default=None
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        verified = self.current.get()
        return verified if verified is not None and verified.token == token else None


class _RequestGuard:
    def __init__(
        self,
        app: ASGIApp,
        settings: GatewaySettings,
        security: TransportSecuritySettings,
        verifier: TokenVerifier,
        verified_request: _RequestTokenVerifier,
        storage: NoteStorage,
        tool_scopes: dict[str, str],
        rate_limiter: SubjectRateLimiter,
        global_limiter: GlobalRateLimiter,
    ) -> None:
        self.app = app
        self.cors = CORSMiddleware(
            self._dispatch,
            allow_origins=list(settings.allowed_origins),
            allow_methods=["POST"],
            allow_headers=["Authorization", "MCP-Protocol-Version", "Mcp-Method", "Mcp-Name"],
            expose_headers=["WWW-Authenticate", "X-Request-ID"],
        )
        self.settings = settings
        self.security = TransportSecurityMiddleware(security)
        self.verifier = verifier
        self.verified_request = verified_request
        self.storage = storage
        self.tool_scopes = tool_scopes
        self.rate_limiter = rate_limiter
        self.global_limiter = global_limiter
        self.metadata_url = settings.resource_url.removesuffix(_MCP_PATH) + _METADATA_PATH

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            try:
                await self.app(scope, receive, send)
            finally:
                await to_thread.run_sync(self.storage.engine.dispose)
            return
        if scope["type"] != "http" or scope["path"] not in {_MCP_PATH, _METADATA_PATH}:
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        if request.url.path == _METADATA_PATH:
            if request.method not in {"GET", "HEAD"}:
                await _failure(405, "method_not_allowed", {"Allow": "GET, HEAD"})(
                    scope, receive, send
                )
                return
            await JSONResponse(
                {
                    "resource": self.settings.resource_url,
                    "authorization_servers": [self.settings.clerk_issuer],
                    "scopes_supported": sorted(set(self.tool_scopes.values())),
                    "bearer_methods_supported": ["header"],
                }
            )(scope, receive, send)
            return

        request_id = uuid4().hex

        async def private_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Request-ID"] = request_id
            await send(message)

        response = await self.security.validate_request(request)
        if response is not None:
            await response(scope, receive, private_send)
            return
        request_context = mcp_request_id.set(request_id)
        try:
            await self.cors(scope, receive, private_send)
        finally:
            mcp_request_id.reset(request_context)

    async def _dispatch(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Authenticate, validate the envelope, then hand off to the MCP app.

        Each step is its own method so the branch that rejects a request is
        obvious on its own (rule 7).
        """
        request = Request(scope, receive)

        if not self.global_limiter.allow():
            await self._reject_rate_limited(request, send, self.global_limiter.retry_after())
            return

        verified, challenge = await self._authenticate(request, send)
        if verified is None:
            return
        if not self.rate_limiter.allow(verified.subject):
            await self._reject_rate_limited(
                request, send, self.rate_limiter.retry_after(verified.subject)
            )
            return
        if not await self._accept_post(request, send):
            return

        body = await self._read_body(request, send)
        if body is None:
            return

        message = _parse_json_message(body)
        if isinstance(message, list):
            await _failure(400, "batch_not_supported")(request.scope, request.receive, send)
            return
        if not await self._authorize_tool_call(request, message, verified, challenge, send):
            return

        await self._run_app(request, body, verified, send)

    async def _reject_rate_limited(self, request: Request, send: Send, retry_after: int) -> None:
        await _failure(
            429,
            "rate_limited",
            {"Retry-After": str(retry_after), "Cache-Control": "no-store"},
        )(request.scope, request.receive, send)

    async def _authenticate(
        self, request: Request, send: Send
    ) -> tuple[AccessToken | None, str]:
        """Resolve and validate the bearer token; `(None, challenge)` on failure."""
        challenge = f'Bearer resource_metadata="{self.metadata_url}"'
        authorization = request.headers.getlist("authorization")
        if len(authorization) > 1 or request.scope["query_string"]:
            await _failure(400, "invalid_request")(request.scope, request.receive, send)
            return None, challenge

        match = _BEARER.fullmatch(authorization[0]) if authorization else None
        verified = None
        if match:
            try:
                verified = await self.verifier.verify_token(match[1])
            except VerifierUnavailableError:
                await _failure(503, "authentication_unavailable")(
                    request.scope, request.receive, send
                )
                return None, challenge

        if not self._token_is_acceptable(verified, match):
            if authorization:
                challenge += ', error="invalid_token"'
            await _failure(401, "unauthorized", {"WWW-Authenticate": challenge})(
                request.scope, request.receive, send
            )
            return None, challenge

        return verified, challenge

    def _token_is_acceptable(self, verified: AccessToken | None, match: re.Match | None) -> bool:
        """Subject, resource, expiry and token binding must all check out."""
        if verified is None or not verified.subject:
            return False
        if (
            self.settings.allowed_subjects is not None
            and verified.subject not in self.settings.allowed_subjects
        ):
            return False
        if verified.resource != self.settings.resource_url:
            return False
        if verified.expires_at is not None and verified.expires_at <= time.time():
            return False
        return not (match is not None and verified.token != match[1])

    async def _accept_post(self, request: Request, send: Send) -> bool:
        """The MCP endpoint is POST + JSON only; anything else is rejected early."""
        if request.method != "POST":
            await _failure(405, "method_not_allowed", {"Allow": "POST"})(
                request.scope, request.receive, send
            )
            return False

        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        content_encoding = request.headers.get("content-encoding", "identity").lower()
        if content_type != "application/json" or content_encoding != "identity":
            await _failure(415, "unsupported_media_type")(request.scope, request.receive, send)
            return False
        return True

    async def _read_body(self, request: Request, send: Send) -> bytes | None:
        """Buffer the body up to the configured cap; None means "stop here"."""
        body = bytearray()
        try:
            async for chunk in request.stream():
                if len(body) + len(chunk) > self.settings.max_body_bytes:
                    await _failure(413, "body_too_large")(request.scope, request.receive, send)
                    return None
                body.extend(chunk)
        except ClientDisconnect:
            return None
        return bytes(body)

    async def _authorize_tool_call(
        self,
        request: Request,
        message: object,
        verified: AccessToken,
        challenge: str,
        send: Send,
    ) -> bool:
        """A `tools/call` needs the scope its tool declares; others pass through."""
        if not (isinstance(message, dict) and message.get("method") == "tools/call"):
            return True

        params = message.get("params")
        tool = params.get("name") if isinstance(params, dict) else None
        required_scope = self.tool_scopes.get(tool) if isinstance(tool, str) else None
        if required_scope is None or required_scope in verified.scopes:
            return True

        await _failure(
            403,
            "insufficient_scope",
            {
                "WWW-Authenticate": (
                    f'{challenge}, error="insufficient_scope", scope="{required_scope}"'
                )
            },
        )(request.scope, request.receive, send)
        return False

    async def _run_app(
        self, request: Request, body: bytes, verified: AccessToken, send: Send
    ) -> None:
        """Replay the buffered body to the SDK with the token in context."""
        first_message = True

        async def replay() -> Message:
            nonlocal first_message
            if first_message:
                first_message = False
                return {"type": "http.request", "body": body, "more_body": False}
            return await request.receive()

        context = self.verified_request.current.set(verified)
        try:
            await self.app(request.scope, replay, send)
        finally:
            self.verified_request.current.reset(context)


def _parse_json_message(body: bytes) -> object:
    """Decode a JSON body; malformed input becomes None (the SDK answers)."""
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        # Let the SDK form the protocol error for malformed JSON.
        return None


def _failure(status: int, error: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": error}, status_code=status, headers=headers)


def create_gateway(
    settings: GatewaySettings,
    *,
    database_url: str,
    cursor_signing_key: str,
    verifier: TokenVerifier,
    pat_digest_key: str | None = None,
    write_fingerprint_key: str | None = None,
) -> ASGIApp:
    """Register the tools and resource-bound credential paths enabled for this service."""
    if not database_url or len(cursor_signing_key.encode("utf-8")) < 32:
        raise ValueError("Supply a gateway database URL and a cursor key of at least 32 bytes.")
    for key in (pat_digest_key, write_fingerprint_key):
        if key is not None and len(key.encode("utf-8")) < 32:
            raise ValueError("MCP credential and fingerprint keys must contain at least 32 bytes.")
    if verifier is None:
        raise ValueError("Supply a gateway token verifier.")
    storage = NoteStorage(database_url=database_url, initialize_sqlite=False)
    workers = CapacityLimiter(4)
    verified_request = _RequestTokenVerifier()
    tools = read_tools(storage, settings.web_origin, cursor_signing_key, workers)
    if write_fingerprint_key is not None:
        tools.extend(write_tools(storage, settings.web_origin, write_fingerprint_key, workers))
    tool_scopes = {tool.name: tool.required_scope for tool in tools}
    external_verifier = verifier
    if pat_digest_key is not None or write_fingerprint_key is not None:
        external_verifier = GatewayVerifier(
            storage, verifier, resource=settings.resource_url, digest_key=pat_digest_key, workers=workers,
        )
    server = MCPServer(
        "Chisos",
        version="0.1.0",
        tools=tools,
        subscriptions=False,
        auth=AuthSettings.model_validate(
            {
                "issuer_url": settings.clerk_issuer,
                "resource_server_url": settings.resource_url,
                "validate_token_resource": True,
            }
        ),
        token_verifier=verified_request,
    )

    @server.custom_route("/healthz", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @server.custom_route("/readyz", methods=["GET"])
    async def ready(_: Request) -> JSONResponse:
        try:
            await to_thread.run_sync(storage.check_note_read_schema, limiter=workers)
            if pat_digest_key is not None or write_fingerprint_key is not None:
                await to_thread.run_sync(
                    partial(storage.check_mcp_credential_schema, writes=write_fingerprint_key is not None),
                    limiter=workers,
                )
        except SQLAlchemyError:
            return _failure(503, "database_unavailable")
        return JSONResponse({"status": "ok"})

    security = TransportSecuritySettings(
        allowed_hosts=[urlsplit(settings.resource_url).netloc],
        allowed_origins=list(settings.allowed_origins),
    )
    transport = server.streamable_http_app(
        streamable_http_path=_MCP_PATH,
        stateless_http=True,
        json_response=True,
        max_request_body_size=settings.max_body_bytes,
        transport_security=security,
    )
    transport.router.redirect_slashes = False
    rate_limiter = SubjectRateLimiter(settings.requests_per_second, settings.requests_per_burst)
    global_limiter = GlobalRateLimiter(
        settings.global_requests_per_second, settings.global_requests_per_burst
    )
    return _RequestGuard(
        transport, settings, security, external_verifier, verified_request, storage, tool_scopes,
        rate_limiter, global_limiter,
    )
