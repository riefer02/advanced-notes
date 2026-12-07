"""Read tools and the external note schema."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from anyio import CapacityLimiter, to_thread
from itsdangerous import BadData, URLSafeTimedSerializer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.tools import Tool
from mcp.types import CallToolResult, InputRequiredResult, TextContent, ToolAnnotations
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from ..services.mcp import NoteScope
from ..services.storage import NoteStorage

READ_SCOPE = "notes:read"
_CURSOR_LIFETIME_SECONDS = 3600
INVALID_NOTE_TEXT = re.compile(r"[\x00\ud800-\udfff]")


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


UtcTimestamp = Annotated[datetime, AfterValidator(_as_utc)]


class NoteMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    folder_path: str
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    archived_at: UtcTimestamp | None
    deleted_at: UtcTimestamp | None
    version: int
    url: str


class NotesPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes: list[NoteMetadata]
    next_cursor: str | None


class NoteChunk(NoteMetadata):
    summary: str | None
    tags: list[str]
    content: str
    next_offset_chars: int | None
    content_length_chars: int


def tool_result(output: BaseModel) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=output.model_dump_json())],
        structured_content=output.model_dump(mode="json"),
    )


def tool_error(code: str, message: str, **details: Any) -> CallToolResult:
    payload = {"code": code, "message": message, **details}
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload))],
        structured_content=payload,
        is_error=True,
    )


class StrictTool(Tool):
    """Enforce the declared scope and validate raw arguments without echoing input."""

    required_scope: NoteScope = READ_SCOPE

    async def run(
        self, arguments: dict[str, Any], context: Context[Any, Any], convert_result: bool = False
    ) -> CallToolResult | InputRequiredResult:
        token = get_access_token()
        if token is None or not token.subject or self.required_scope not in token.scopes:
            return tool_error("insufficient_scope", f"This tool requires {self.required_scope}.")
        try:
            self.fn_metadata.arg_model.model_validate(arguments, strict=True, extra="forbid")
        except ValidationError:
            return tool_error("validation_error", "Arguments do not match the tool schema.")
        return await super().run(arguments, context, convert_result)


def scoped_tool(handler: Callable[..., Any], scope: NoteScope, annotations: ToolAnnotations) -> StrictTool:
    tool = StrictTool.from_function(handler, annotations=annotations)
    tool.required_scope = scope
    tool.parameters["additionalProperties"] = False
    return tool


def note_url(web_origin: str, note_id: str) -> str:
    return f"{web_origin}/notes?{urlencode({'note': note_id})}"


def _note_metadata(row: Mapping[str, Any], web_origin: str) -> NoteMetadata:
    return NoteMetadata(
        id=row["id"],
        title=INVALID_NOTE_TEXT.sub("\ufffd", row["title"])[:500],
        folder_path=INVALID_NOTE_TEXT.sub("\ufffd", row["folder_path"])[:500],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        archived_at=row["archived_at"],
        deleted_at=row["deleted_at"],
        version=row["version"] or 1,
        url=note_url(web_origin, row["id"]),
    )


def read_tools(
    storage: NoteStorage, web_origin: str, cursor_signing_key: str, workers: CapacityLimiter
) -> list[StrictTool]:
    async def list_notes(
        view: Literal["active", "archived", "trash"] = "active",
        limit: Annotated[int, Field(ge=1, le=50)] = 20,
        cursor: Annotated[str, Field(min_length=1, max_length=2048)] | None = None,
    ) -> Annotated[CallToolResult, NotesPage]:
        """List your note metadata in creation order. Requires notes:read."""
        user_id = get_access_token().subject

        signer = URLSafeTimedSerializer(
            cursor_signing_key,
            salt=f"chisos-mcp:{view}:{user_id}",
            signer_kwargs={"digest_method": sha256},
        )
        before = None
        if cursor is not None:
            try:
                version, timestamp, note_id = signer.loads(cursor, max_age=_CURSOR_LIFETIME_SECONDS)
                if version != 1:
                    raise ValueError("Unsupported cursor version")
                before = (datetime.fromisoformat(timestamp), note_id)
            except (BadData, TypeError, ValueError):
                return tool_error("invalid_cursor", "The cursor is invalid or has expired.")

        try:
            rows = await to_thread.run_sync(
                partial(storage.list_note_metadata, user_id, view, limit + 1, before=before),
                limiter=workers,
            )
        except (SQLAlchemyError, UnicodeError):
            return tool_error("retryable", "Notes are temporarily unavailable.")

        page = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = page[-1]
            next_cursor = signer.dumps([1, last["created_at"].isoformat(), last["id"]])
        return tool_result(
            NotesPage(
                notes=[_note_metadata(row, web_origin) for row in page],
                next_cursor=next_cursor,
            )
        )

    async def get_note(
        note_id: Annotated[str, Field(min_length=1, max_length=128)],
        offset_chars: Annotated[int, Field(ge=0)] = 0,
        max_chars: Annotated[int, Field(ge=1, le=32_000)] = 8_000,
        expected_version: Annotated[int, Field(ge=1)] | None = None,
    ) -> Annotated[CallToolResult, NoteChunk]:
        """Read a chunk of your note, including archived or trashed notes. Requires notes:read."""
        user_id = get_access_token().subject
        if INVALID_NOTE_TEXT.search(note_id) or (offset_chars and expected_version is None):
            return tool_error(
                "validation_error", "Use a valid note ID and include the version for later chunks."
            )

        try:
            row = await to_thread.run_sync(
                storage.get_note_with_metadata, user_id, note_id, limiter=workers
            )
        except (SQLAlchemyError, UnicodeError):
            return tool_error("retryable", "The note is temporarily unavailable.")
        if row is None:
            return tool_error("not_found", "Note not found.")

        metadata = _note_metadata(row, web_origin)
        if expected_version is not None and expected_version != metadata.version:
            return tool_error(
                "version_conflict",
                "The note changed. Read it again from the beginning.",
                current_version=metadata.version,
            )

        body = row["content"]
        if offset_chars > len(body):
            return tool_error("validation_error", "The offset is past the end of the note.")
        end = offset_chars + max_chars
        summary = row["summary"]
        return tool_result(
            NoteChunk(
                **metadata.model_dump(),
                summary=INVALID_NOTE_TEXT.sub("\ufffd", summary[:1000]) if summary is not None else None,
                tags=[
                    INVALID_NOTE_TEXT.sub("\ufffd", tag[:50])
                    for tag in row["tags"][:20]
                    if isinstance(tag, str)
                ],
                content=INVALID_NOTE_TEXT.sub("\ufffd", body[offset_chars:end]),
                next_offset_chars=end if end < len(body) else None,
                content_length_chars=len(body),
            )
        )

    return [
        scoped_tool(handler, READ_SCOPE, ToolAnnotations(read_only_hint=True))
        for handler in (list_notes, get_note)
    ]
