"""MCP credential format and token helpers.

Lives outside `services` so storage can validate a token without importing the
service layer.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Literal

NoteScope = Literal["notes:read", "notes:create", "notes:update", "notes:delete"]
NOTE_SCOPES: tuple[NoteScope, ...] = ("notes:read", "notes:create", "notes:update", "notes:delete")
PAT_PREFIX = "chisos_pat_"
MCP_AUDIT_PAGE_MAX = 100

_PAT = re.compile(r"chisos_pat_([A-Za-z0-9_-]{22})\.[A-Za-z0-9_-]{43}", re.ASCII)


def pat_id(token: str) -> str | None:
    match = _PAT.fullmatch(token)
    return match[1] if match else None


def pat_digest(token: str, key: str) -> str:
    return hmac.new(key.encode(), token.encode(), hashlib.sha256).hexdigest()
