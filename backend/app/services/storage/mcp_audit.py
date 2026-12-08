"""Append-only MCP events and bounded account history queries."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.orm import Session

from ...database import MCPAuditEvent, MCPPersonalToken
from ...lib.clock import utc_now

AuditAction = Literal["issue_token", "revoke_token", "create", "update", "delete", "restore"]
AuditOutcome = Literal["succeeded", "changed", "unchanged", "replayed"]
CredentialType = Literal["pat", "oauth"]
MCP_AUDIT_PAGE_MAX = 100
_RETENTION = timedelta(days=30)
_PRUNE_BATCH = 1_000
_REVOCATION_BATCH = 100


class InvalidAuditCursorError(ValueError):
    """The cursor is missing, expired, or belongs to another account."""


class MCPAuditEntry(BaseModel):
    id: str
    occurred_at: datetime
    action: AuditAction
    outcome: AuditOutcome
    credential_type: CredentialType
    credential_id: str | None
    note_id: str | None
    request_id: str | None
    original_event_id: str | None


class MCPAuditPage(BaseModel):
    events: list[MCPAuditEntry]
    next_cursor: str | None


def append_mcp_audit_event(
    session: Session,
    user_id: str,
    occurred_at: datetime,
    action: AuditAction,
    outcome: AuditOutcome,
    *,
    credential_type: CredentialType,
    credential_id: str | None = None,
    note_id: str | None = None,
    request_id: str | None = None,
    original_event_id: str | None = None,
) -> str:
    event_id = uuid4().hex
    session.add(
        MCPAuditEvent(
            id=event_id,
            user_id=user_id,
            occurred_at=occurred_at,
            action=action,
            outcome=outcome,
            credential_type=credential_type,
            credential_id=credential_id,
            note_id=note_id,
            request_id=request_id,
            original_event_id=original_event_id,
        )
    )
    return event_id


class MCPAuditStorageMixin:
    def get_mcp_revocation_backlog(self) -> tuple[int, datetime | None]:
        """Return the count and oldest timestamp for pending audit reconciliation."""
        with self._session_scope() as session:
            count, oldest = session.execute(
                select(func.count(), func.min(MCPPersonalToken.revoked_at)).where(
                    MCPPersonalToken.revocation_audit_pending.is_(True)
                )
            ).one()
        return count, oldest

    def reconcile_mcp_revocation_audit(self, user_id: str | None = None) -> None:
        """Record a bounded batch of committed revocations and clear their pending flags."""
        pending = (
            MCPPersonalToken.revocation_audit_pending.is_(True),
            MCPPersonalToken.revoked_at > utc_now() - _RETENTION,
        )
        if user_id is not None:
            pending += (MCPPersonalToken.user_id == user_id,)
        candidates = (
            select(MCPPersonalToken.id)
            .where(*pending)
            .order_by(MCPPersonalToken.revoked_at, MCPPersonalToken.id)
            .limit(_REVOCATION_BATCH)
            .with_for_update(skip_locked=True)
        )
        with self._session_scope() as session:
            revoked = session.execute(
                update(MCPPersonalToken)
                .where(*pending, MCPPersonalToken.id.in_(candidates))
                .values(revocation_audit_pending=False)
                .returning(
                    MCPPersonalToken.id, MCPPersonalToken.user_id, MCPPersonalToken.revoked_at
                )
            )
            for token_id, owner_id, revoked_at in revoked:
                append_mcp_audit_event(
                    session,
                    owner_id,
                    revoked_at,
                    "revoke_token",
                    "succeeded",
                    credential_type="pat",
                    credential_id=token_id,
                )

    def prune_mcp_audit_events(self) -> None:
        expired = (
            select(MCPAuditEvent.id)
            .where(MCPAuditEvent.occurred_at <= utc_now() - _RETENTION)
            .order_by(MCPAuditEvent.occurred_at, MCPAuditEvent.id)
            .limit(_PRUNE_BATCH)
        )
        with self._session_scope() as session:
            session.execute(delete(MCPAuditEvent).where(MCPAuditEvent.id.in_(expired)))

    def list_mcp_audit_events(
        self, user_id: str, *, limit: int, cursor: str | None = None
    ) -> MCPAuditPage:
        if not 1 <= limit <= MCP_AUDIT_PAGE_MAX:
            raise ValueError("MCP audit page size is out of range.")
        with self._session_scope() as session:
            visible = (
                MCPAuditEvent.user_id == user_id,
                MCPAuditEvent.occurred_at > utc_now() - _RETENTION,
            )
            query = select(MCPAuditEvent).where(*visible)
            if cursor is not None:
                occurred_at = session.scalar(
                    select(MCPAuditEvent.occurred_at).where(*visible, MCPAuditEvent.id == cursor)
                )
                if occurred_at is None:
                    raise InvalidAuditCursorError()
                query = query.where(
                    tuple_(MCPAuditEvent.occurred_at, MCPAuditEvent.id) < (occurred_at, cursor)
                )
            rows = session.scalars(
                query.order_by(MCPAuditEvent.occurred_at.desc(), MCPAuditEvent.id.desc()).limit(
                    limit + 1
                )
            ).all()
            return MCPAuditPage(
                events=[
                    MCPAuditEntry(
                        id=row.id,
                        occurred_at=row.occurred_at.replace(tzinfo=UTC),
                        action=row.action,
                        outcome=row.outcome,
                        credential_type=row.credential_type,
                        credential_id=row.credential_id,
                        note_id=row.note_id,
                        request_id=row.request_id,
                        original_event_id=row.original_event_id,
                    )
                    for row in rows[:limit]
                ],
                next_cursor=rows[limit - 1].id if len(rows) > limit else None,
            )
