"""Resolve scoped MCP credentials without accepting browser session tokens."""

from contextvars import ContextVar

from anyio import CapacityLimiter, to_thread
from mcp.server.auth.provider import AccessToken, TokenVerifier
from sqlalchemy.exc import SQLAlchemyError

from ..services.mcp import PAT_PREFIX
from ..services.storage import NoteStorage

mcp_request_id: ContextVar[str | None] = ContextVar("mcp_request_id", default=None)


class VerifierUnavailableError(Exception):
    """The credential backend is unavailable."""


class GatewayVerifier:
    def __init__(
        self,
        storage: NoteStorage,
        oauth: TokenVerifier,
        *,
        resource: str,
        digest_key: str | None,
        workers: CapacityLimiter,
    ) -> None:
        self.storage = storage
        self.oauth = oauth
        self.resource = resource
        self.digest_key = digest_key
        self.workers = workers

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            if token.startswith(PAT_PREFIX):
                if self.digest_key is None:
                    return None
                grant = await to_thread.run_sync(self._resolve_pat, token, limiter=self.workers)
                if grant is None:
                    return None
                subject, info = grant
                return AccessToken(
                    token=token,
                    subject=subject,
                    client_id=info.id,
                    scopes=info.scopes,
                    resource=self.resource,
                    expires_at=int(info.expires_at.timestamp()),
                )

            verified = await self.oauth.verify_token(token)
            if (
                verified
                and verified.subject
                and await to_thread.run_sync(
                    self.storage.mcp_account_deleted, verified.subject, limiter=self.workers
                )
            ):
                return None
            return verified
        except SQLAlchemyError:
            raise VerifierUnavailableError() from None

    def _resolve_pat(self, token: str):
        return self.storage.resolve_mcp_token(
            token, digest_key=self.digest_key, resource=self.resource
        )
