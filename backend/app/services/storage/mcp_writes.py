"""Transactional note changes, idempotency receipts, and write quotas."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta
from typing import Literal, TypedDict

from pydantic import BaseModel
from sqlalchemy import delete, select, tuple_
from sqlalchemy.orm import Session

from ...database import MCPWriteCounter, MCPWriteOperation, Note
from ...errors import NoteVersionConflictError
from ...lib.clock import utc_now
from ...models import NoteMetadata
from .embedding_jobs import enqueue_note_embedding
from .engine import _deserialize_tags
from .mcp import check_mcp_write
from .mcp_audit import AuditOutcome, append_mcp_audit_event

WriteAction = Literal["create", "update", "delete", "restore"]
WRITE_SCOPES = {
    "create": "notes:create",
    "update": "notes:update",
    "delete": "notes:delete",
    "restore": "notes:delete",
}
_WRITE_LIMITS = {"create": (10, 250), "update": (30, 1000), "trash": (30, 500)}
_AUDIT_WRITE_LIMITS = (120, 2_500)
_RETRY_WINDOW = timedelta(days=7)


class NotePatch(TypedDict, total=False):
    content: str
    title: str
    summary: str | None
    folder_path: str
    tags: list[str]


class NoteWriteReceipt(BaseModel):
    id: str
    version: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    changed: bool
    replayed: bool = False
    audit_event_id: str | None = None


class NoteWriteError(Exception):
    def __init__(self, code: str, message: str, **details: int):
        super().__init__(message)
        self.code = code
        self.details = details


def _consume_quota(
    session: Session, user_id: str, bucket: str, limits: tuple[int, int], now: datetime
) -> None:
    minute_end = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    day_end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    windows = ((f"{bucket}:minute", minute_end), (f"{bucket}:day", day_end))
    counters = {
        (counter.action, counter.window_end): counter
        for counter in session.scalars(
            select(MCPWriteCounter).where(
                MCPWriteCounter.user_id == user_id,
                tuple_(MCPWriteCounter.action, MCPWriteCounter.window_end).in_(windows),
            )
        )
    }
    for (counter_name, window_end), limit in zip(windows, limits, strict=True):
        counter = counters.get((counter_name, window_end))
        if counter is None:
            session.add(
                MCPWriteCounter(
                    user_id=user_id, action=counter_name, window_end=window_end, count=1
                )
            )
        elif counter.count >= limit:
            raise NoteWriteError(
                "rate_limited",
                "The MCP write request limit is exhausted."
                if bucket == "audit"
                else "The note write quota is exhausted.",
                retry_after=max(1, int((window_end - now).total_seconds()) + 1),
            )
        else:
            counter.count += 1


def _consume_write_quota(
    session: Session, user_id: str, action: WriteAction, now: datetime
) -> None:
    bucket = "trash" if action in ("delete", "restore") else action
    _consume_quota(session, user_id, bucket, _WRITE_LIMITS[bucket], now)


def _locked_note(session: Session, user_id: str, note_id: str) -> Note | None:
    return session.scalar(
        select(Note).where(Note.user_id == user_id, Note.id == note_id).with_for_update()
    )


def _replay_receipt(
    session: Session, user_id: str, operation: MCPWriteOperation, fingerprint: str
) -> NoteWriteReceipt:
    if not hmac.compare_digest(operation.fingerprint, fingerprint):
        raise NoteWriteError("idempotency_conflict", "This key was used with different input.")
    receipt = NoteWriteReceipt.model_validate(operation.receipt)
    note = _locked_note(session, user_id, receipt.id)
    if note is None or (
        operation.operation in {"create", "update"} and note.deleted_at is not None
    ):
        raise NoteWriteError("note_unavailable", "The note is no longer available for replay.")
    return receipt.model_copy(update={"replayed": True})


class MCPWriteStorageMixin:
    def write_mcp_note(
        self,
        user_id: str,
        action: WriteAction,
        *,
        idempotency_key: str | None,
        fingerprint_key: str,
        token_id: str | None = None,
        oauth_client_id: str | None = None,
        request_id: str | None = None,
        note_id: str | None = None,
        expected_version: int | None = None,
        patch: NotePatch | None = None,
    ) -> NoteWriteReceipt:
        """Commit the mutation, quota, embedding job, receipt, and audit event together."""
        payload = patch or {}
        with self._session_scope() as session:
            check_mcp_write(session, user_id, token_id, WRITE_SCOPES[action])
            now = utc_now()
            session.execute(
                delete(MCPWriteCounter).where(
                    MCPWriteCounter.user_id == user_id, MCPWriteCounter.window_end <= now
                )
            )
            _consume_quota(session, user_id, "audit", _AUDIT_WRITE_LIMITS, now)
            credential_type = "pat" if token_id else "oauth"
            credential_id = token_id or oauth_client_id
            operation = None
            fingerprint = None
            receipt = None
            if idempotency_key is not None:
                fingerprint = hmac.new(
                    fingerprint_key.encode(),
                    json.dumps([1, note_id, expected_version, payload], sort_keys=True).encode(),
                    hashlib.sha256,
                ).hexdigest()
                operation = session.get(
                    MCPWriteOperation, (user_id, action, idempotency_key), with_for_update=True
                )
                if operation is not None and operation.expires_at > now:
                    receipt = _replay_receipt(session, user_id, operation, fingerprint)

            if receipt is None:
                note, changed = self._apply_mcp_note_write(
                    session, user_id, action, note_id, expected_version, payload
                )
                if changed:
                    _consume_write_quota(session, user_id, action, now)
                    if action in {"create", "update", "restore"}:
                        session.flush()
                        enqueue_note_embedding(session, note, now)
                receipt = NoteWriteReceipt(
                    id=note.id,
                    version=note.version or 1,
                    created_at=note.created_at,
                    updated_at=note.updated_at,
                    deleted_at=note.deleted_at,
                    changed=changed,
                )
            outcome: AuditOutcome = "changed" if receipt.changed else "unchanged"
            if receipt.replayed:
                outcome = "replayed"
            audit_event_id = append_mcp_audit_event(
                session,
                user_id,
                now,
                action,
                outcome,
                credential_type=credential_type,
                credential_id=credential_id,
                note_id=receipt.id,
                request_id=request_id,
                original_event_id=receipt.audit_event_id,
            )
            if receipt.replayed:
                return receipt
            receipt.audit_event_id = audit_event_id
            if idempotency_key is not None:
                if operation is None:
                    operation = MCPWriteOperation(
                        user_id=user_id, operation=action, key=idempotency_key
                    )
                    session.add(operation)
                operation.fingerprint = fingerprint
                operation.receipt = receipt.model_dump(mode="json")
                operation.expires_at = now + _RETRY_WINDOW
                self._prune_write_receipts(session, user_id, now)
            return receipt

    def _apply_mcp_note_write(
        self,
        session: Session,
        user_id: str,
        action: WriteAction,
        note_id: str | None,
        expected_version: int | None,
        patch: NotePatch,
    ) -> tuple[Note, bool]:
        if action == "create":
            metadata = NoteMetadata(
                title=patch["title"],
                summary=patch.get("summary"),
                folder_path=patch["folder_path"],
                tags=patch.get("tags", []),
                confidence=1.0,
                model_version="manual",
                source="manual",
            )
            return self._insert_note_in_session(session, user_id, patch["content"], metadata), True

        note = _locked_note(session, user_id, note_id)
        if note is None:
            raise NoteWriteError("not_found", "Note not found.")
        if action == "update" and note.deleted_at is not None:
            raise NoteWriteError("note_trashed", "Restore the note before editing it.")
        if expected_version is not None and expected_version != note.version:
            raise NoteVersionConflictError(note.version)
        if action != "update":
            changed = self._set_note_trashed(session, user_id, note.id, trashed=action == "delete")
            if changed:
                session.refresh(note)
            return note, changed
        current_tags = _deserialize_tags(note.tags)
        modified = {
            field: value
            for field, value in patch.items()
            if value != (current_tags if field == "tags" else getattr(note, field))
        }
        content = modified.pop("content", None)
        # The tool already validated supplied fields. Do not validate or rewrite
        # omitted fields against today's limits for notes from older imports.
        metadata = NoteMetadata.model_construct(**modified) if modified else None
        changed = self._update_note_in_session(
            session,
            note,
            content,
            metadata,
            expected_version=expected_version,
            clear_summary="summary" in modified,
            edit_source="mcp",
            metadata_fields=frozenset(modified),
        )
        return note, changed

    @staticmethod
    def _prune_write_receipts(session: Session, user_id: str, now: datetime) -> None:
        # Flush first so a refreshed receipt cannot appear in the expired set.
        session.flush()
        for row in session.scalars(
            select(MCPWriteOperation)
            .where(
                MCPWriteOperation.user_id == user_id,
                MCPWriteOperation.expires_at <= now,
            )
            .limit(100)
        ):
            session.delete(row)
