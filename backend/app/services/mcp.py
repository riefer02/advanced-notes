"""MCP scopes, token format, and credential settings shared by both servers."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from ..lib.clock import utc_now
from ..lib.mcp_token import NOTE_SCOPES, PAT_PREFIX, NoteScope, pat_digest, pat_id

# Re-exported for existing callers; the helper itself lives in app.lib so that
# storage code never has to import from services.
__all__ = ["NOTE_SCOPES", "NoteScope", "PAT_PREFIX", "pat_digest", "pat_id", "utc_now"]




def validate_resource(url: str) -> None:
    resource = urlsplit(url)
    if (
        not resource.hostname
        or resource.username is not None
        or url != f"{resource.scheme}://{resource.netloc}/mcp"
        or not (
            resource.scheme == "https"
            or (
                resource.scheme == "http" and resource.hostname in {"localhost", "127.0.0.1", "::1"}
            )
        )
    ):
        raise ValueError("MCP_RESOURCE_URL must be an HTTPS /mcp URL, or HTTP on loopback.")


def mcp_allowed_subjects() -> frozenset[str]:
    """Require an explicit account list for the hosted MCP pilot."""
    return frozenset(os.getenv("MCP_ALLOWED_SUBJECTS", "").split())


def mcp_secret(name: str) -> str | None:
    value = os.getenv(name)
    if value is not None and len(value.encode()) < 32:
        raise ValueError(f"{name} must contain at least 32 bytes.")
    return value
