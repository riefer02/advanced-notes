"""MCP scopes, token format, and credential settings shared by both servers."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from typing import Literal
from urllib.parse import urlsplit

from ..lib.clock import utc_now

NoteScope = Literal["notes:read", "notes:create", "notes:update", "notes:delete"]
NOTE_SCOPES: tuple[NoteScope, ...] = ("notes:read", "notes:create", "notes:update", "notes:delete")
PAT_PREFIX = "chisos_pat_"
_PAT = re.compile(r"chisos_pat_([A-Za-z0-9_-]{22})\.[A-Za-z0-9_-]{43}", re.ASCII)


# Re-exported for existing callers; the helper itself lives in app.lib so that
# storage code never has to import from services.
__all__ = ["NOTE_SCOPES", "NoteScope", "PAT_PREFIX", "pat_digest", "pat_id", "utc_now"]


def pat_id(token: str) -> str | None:
    match = _PAT.fullmatch(token)
    return match[1] if match else None


def pat_digest(token: str, key: str) -> str:
    return hmac.new(key.encode(), token.encode(), hashlib.sha256).hexdigest()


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
