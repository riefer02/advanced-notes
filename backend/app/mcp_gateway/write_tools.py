"""MCP input schemas and receipts for note mutations."""

from __future__ import annotations

from functools import partial
from typing import Annotated

from anyio import CapacityLimiter, to_thread
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from pydantic.experimental.missing_sentinel import MISSING
from sqlalchemy.exc import SQLAlchemyError

from ..errors import InvalidPersonalTokenError, MCPAccountDeletedError, NoteVersionConflictError
from ..lib.folders import normalize_folder_path
from ..services.mcp import pat_id
from ..services.storage import NoteStorage
from ..services.storage.mcp_writes import WRITE_SCOPES, NotePatch, NoteWriteError, WriteAction
from .auth import mcp_request_id
from .tools import (
    INVALID_NOTE_TEXT,
    StrictTool,
    UtcTimestamp,
    note_url,
    scoped_tool,
    tool_error,
    tool_result,
)


def _safe_text(value: str) -> str:
    if INVALID_NOTE_TEXT.search(value):
        raise ValueError("Invalid Unicode in note field.")
    return value


NoteId = Annotated[str, Field(min_length=1, max_length=128), AfterValidator(_safe_text)]
Content = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200_000),
    AfterValidator(_safe_text),
]
Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    AfterValidator(_safe_text),
]
Summary = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=1000), AfterValidator(_safe_text)
]
Folder = Annotated[
    str, Field(max_length=500), AfterValidator(_safe_text), AfterValidator(normalize_folder_path)
]
Tag = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=50),
    AfterValidator(_safe_text),
]
Tags = Annotated[list[Tag], Field(max_length=20)]
Version = Annotated[int, Field(ge=1)]
IdempotencyKey = Annotated[str, Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$")]


class WriteResult(BaseModel):
    id: str
    url: str
    version: int
    replayed: bool


class CreatedNote(WriteResult):
    created_at: UtcTimestamp


class UpdatedNote(WriteResult):
    updated_at: UtcTimestamp


class TrashedNote(WriteResult):
    deleted_at: UtcTimestamp
    already_trashed: bool


class RestoredNote(WriteResult):
    updated_at: UtcTimestamp
    restored: bool


class _WriteExecutor:
    """Runs one write and shapes the MCP result.

    Split out of `write_tools` so the tool table stays a table (C901) and the
    error taxonomy for writes lives in one place.
    """

    def __init__(
        self,
        storage: NoteStorage,
        web_origin: str,
        fingerprint_key: str,
        workers: CapacityLimiter,
    ) -> None:
        self._storage = storage
        self._web_origin = web_origin
        self._fingerprint_key = fingerprint_key
        self._workers = workers

    async def execute(
        self,
        action: WriteAction,
        idempotency_key: str | None,
        *,
        patch: NotePatch | None = None,
        note_id: str | None = None,
        expected_version: int | None = None,
    ) -> CallToolResult:
        token = get_access_token()
        token_id = pat_id(token.token)
        try:
            receipt = await to_thread.run_sync(
                partial(
                    self._storage.write_mcp_note,
                    token.subject,
                    action,
                    idempotency_key=idempotency_key,
                    fingerprint_key=self._fingerprint_key,
                    token_id=token_id,
                    oauth_client_id=token.client_id if token_id is None else None,
                    request_id=mcp_request_id.get(),
                    note_id=note_id,
                    expected_version=expected_version,
                    patch=patch,
                ),
                limiter=self._workers,
            )
        except NoteVersionConflictError as exc:
            return tool_error(
                "version_conflict",
                "The note changed. Read it again before editing.",
                current_version=exc.current_version,
            )
        except NoteWriteError as exc:
            return tool_error(exc.code, str(exc), **exc.details)
        except (MCPAccountDeletedError, InvalidPersonalTokenError):
            return tool_error("invalid_token", "This credential can no longer write notes.")
        except (SQLAlchemyError, UnicodeError):
            return tool_error("retryable", "Notes are temporarily unavailable.")

        return self._shaped(action, receipt)

    def _shaped(self, action: WriteAction, receipt) -> CallToolResult:  # noqa: ANN001
        common = WriteResult(
            id=receipt.id,
            version=receipt.version,
            url=note_url(self._web_origin, receipt.id),
            replayed=receipt.replayed,
        ).model_dump()
        if action == "create":
            return tool_result(CreatedNote(**common, created_at=receipt.created_at))
        if action == "update":
            return tool_result(UpdatedNote(**common, updated_at=receipt.updated_at))
        if action == "delete":
            return tool_result(
                TrashedNote(
                    **common, deleted_at=receipt.deleted_at, already_trashed=not receipt.changed
                )
            )
        return tool_result(
            RestoredNote(**common, updated_at=receipt.updated_at, restored=receipt.changed)
        )


def write_tools(
    storage: NoteStorage, web_origin: str, fingerprint_key: str, workers: CapacityLimiter
) -> list[StrictTool]:
    executor = _WriteExecutor(storage, web_origin, fingerprint_key, workers)

    async def create_note(
        content: Content,
        idempotency_key: IdempotencyKey,
        title: Title | None = None,
        summary: Summary | None = None,
        folder_path: Folder = "inbox",
        tags: Tags | None = None,
    ) -> Annotated[CallToolResult, CreatedNote]:
        """Create a note. Retry with the same idempotency key. Requires notes:create."""
        first_line = next(
            (line.strip() for line in content.splitlines() if line.strip()), "Untitled note"
        )
        return await executor.execute(
            "create",
            idempotency_key,
            patch={
                "content": content,
                "title": title or first_line[:500],
                "summary": summary,
                "folder_path": folder_path,
                "tags": list(dict.fromkeys(tags or [])),
            },
        )

    async def update_note(
        note_id: NoteId,
        expected_version: Version,
        idempotency_key: IdempotencyKey,
        content: Content | MISSING = MISSING,
        title: Title | MISSING = MISSING,
        summary: Summary | None | MISSING = MISSING,
        folder_path: Folder | MISSING = MISSING,
        tags: Tags | MISSING = MISSING,
    ) -> Annotated[CallToolResult, UpdatedNote]:
        """Update supplied fields and keep a revision. Requires notes:update."""
        patch: NotePatch = {}
        if content is not MISSING:
            patch["content"] = content
        if title is not MISSING:
            patch["title"] = title
        if summary is not MISSING:
            patch["summary"] = summary
        if folder_path is not MISSING:
            patch["folder_path"] = folder_path
        if tags is not MISSING:
            patch["tags"] = list(dict.fromkeys(tags))
        if not patch:
            return tool_error("validation_error", "Supply at least one field to update.")
        return await executor.execute(
            "update",
            idempotency_key,
            patch=patch,
            note_id=note_id,
            expected_version=expected_version,
        )

    async def delete_note(
        note_id: NoteId,
        expected_version: Version | None = None,
        idempotency_key: IdempotencyKey | None = None,
    ) -> Annotated[CallToolResult, TrashedNote]:
        """Move a note to Trash. Supply a retry key for delayed retries. Requires notes:delete."""
        return await executor.execute(
            "delete", idempotency_key, note_id=note_id, expected_version=expected_version
        )

    async def restore_note(
        note_id: NoteId,
        idempotency_key: IdempotencyKey | None = None,
    ) -> Annotated[CallToolResult, RestoredNote]:
        """Restore a trashed note. Supply a retry key for delayed retries. Requires notes:delete."""
        return await executor.execute("restore", idempotency_key, note_id=note_id)

    return [
        scoped_tool(
            handler,
            WRITE_SCOPES[action],
            ToolAnnotations(destructive_hint=action == "delete", idempotent_hint=True),
        )
        for action, handler in (
            ("create", create_note),
            ("update", update_note),
            ("delete", delete_note),
            ("restore", restore_note),
        )
    ]
