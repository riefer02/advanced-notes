"""Account serialization and storage for personal MCP credentials."""

from __future__ import annotations

import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select, tuple_, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ...database import (
    MCPAccountState,
    MCPAuditEvent,
    MCPPersonalToken,
    MCPWriteCounter,
    MCPWriteOperation,
    NoteEmbeddingJob,
)
from ...lib.clock import utc_now
from ..mcp import PAT_PREFIX, NoteScope, pat_digest, pat_id
from .engine import insert_for_session
from .mcp_audit import append_mcp_audit_event

logger = logging.getLogger(__name__)
_TOKEN_LIMIT = 10
_LAST_USED_INTERVAL = timedelta(minutes=15)


class MCPAccountDeletedError(Exception):
    """The account has been deleted and cannot perform MCP operations."""


class InvalidPersonalTokenError(Exception):
    """The credential expired or was revoked before a write could start."""


class PersonalTokenLimitError(Exception):
    """The account has reached its active personal token limit."""


class PersonalTokenInfo(BaseModel):
    id: str
    label: str
    hint: str
    scopes: list[NoteScope]
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    last_used_at: datetime | None


def _token_info(row: MCPPersonalToken) -> PersonalTokenInfo:
    return PersonalTokenInfo(
        id=row.id,
        label=row.label,
        hint=f"{PAT_PREFIX}{row.id[:6]}…",
        scopes=row.scopes,
        created_at=row.created_at.replace(tzinfo=UTC),
        expires_at=row.expires_at.replace(tzinfo=UTC),
        revoked_at=row.revoked_at.replace(tzinfo=UTC) if row.revoked_at else None,
        last_used_at=row.last_used_at.replace(tzinfo=UTC) if row.last_used_at else None,
    )


def lock_mcp_account(session: Session, user_id: str) -> MCPAccountState:
    """Take the per-account write lock before reading the deletion marker."""
    statement = insert_for_session(session, MCPAccountState).values(user_id=user_id)
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[MCPAccountState.user_id], set_={"user_id": statement.excluded.user_id}
        )
    )
    return session.get(MCPAccountState, user_id)


def check_mcp_write(session: Session, user_id: str, token_id: str | None, scope: NoteScope) -> None:
    if lock_mcp_account(session, user_id).deleted_at is not None:
        raise MCPAccountDeletedError()
    if token_id is None:
        return
    row = session.scalar(
        select(MCPPersonalToken).where(
            MCPPersonalToken.user_id == user_id,
            MCPPersonalToken.id == token_id,
            MCPPersonalToken.revoked_at.is_(None),
            MCPPersonalToken.expires_at > utc_now(),
        )
    )
    if row is None or scope not in row.scopes:
        raise InvalidPersonalTokenError()


class MCPTokenStorageMixin:
    def prune_mcp_records(self) -> None:
        """Bound expired bookkeeping from the app worker, even for inactive accounts."""
        now = utc_now()
        with self._session_scope() as session:
            # Only remove a guard after Clerk no longer recognizes the user.
            obsolete_guard = MCPAccountState.clerk_deleted_at < now - timedelta(days=120)
            expired_accounts = select(MCPAccountState.user_id).where(obsolete_guard).limit(100)
            session.execute(
                delete(MCPAccountState).where(
                    obsolete_guard, MCPAccountState.user_id.in_(expired_accounts)
                )
            )
            token_cutoff = now - timedelta(days=30)
            expired_token = or_(
                MCPPersonalToken.expires_at < token_cutoff,
                MCPPersonalToken.revoked_at < token_cutoff,
            )
            may_prune = or_(
                MCPPersonalToken.revocation_audit_pending.is_(False),
                MCPPersonalToken.revoked_at <= token_cutoff,
            )
            expired_tokens = select(MCPPersonalToken.id).where(expired_token, may_prune).limit(100)
            session.execute(
                delete(MCPPersonalToken).where(
                    expired_token, may_prune, MCPPersonalToken.id.in_(expired_tokens)
                )
            )
            for table, cutoff in (
                (MCPWriteOperation, MCPWriteOperation.expires_at),
                (MCPWriteCounter, MCPWriteCounter.window_end),
            ):
                keys = tuple(table.__table__.primary_key.columns)
                expired = select(*keys).where(cutoff <= now).limit(100)
                session.execute(delete(table).where(cutoff <= now, tuple_(*keys).in_(expired)))

    def mcp_account_deleted(self, user_id: str) -> bool:
        with self._session_scope() as session:
            row = session.get(MCPAccountState, user_id)
            return row is not None and row.deleted_at is not None

    def list_mcp_tokens(self, user_id: str) -> list[PersonalTokenInfo]:
        with self._session_scope() as session:
            active = MCPPersonalToken.revoked_at.is_(None) & (
                MCPPersonalToken.expires_at > utc_now()
            )
            rows = session.scalars(
                select(MCPPersonalToken)
                .where(MCPPersonalToken.user_id == user_id)
                .order_by(
                    active.desc(), MCPPersonalToken.created_at.desc(), MCPPersonalToken.id.desc()
                )
                .limit(100)
            )
            return [_token_info(row) for row in rows]

    def create_mcp_token(
        self,
        user_id: str,
        *,
        label: str,
        scopes: list[NoteScope],
        expires_in_days: int,
        resource: str,
        digest_key: str,
    ) -> tuple[PersonalTokenInfo, str]:
        with self._session_scope() as session:
            if lock_mcp_account(session, user_id).deleted_at is not None:
                raise MCPAccountDeletedError()
            now = utc_now()
            count = session.scalar(
                select(func.count())
                .select_from(MCPPersonalToken)
                .where(
                    MCPPersonalToken.user_id == user_id,
                    MCPPersonalToken.revoked_at.is_(None),
                    MCPPersonalToken.expires_at > now,
                )
            )
            if count >= _TOKEN_LIMIT:
                raise PersonalTokenLimitError()
            public_id = secrets.token_urlsafe(16)
            credential = f"{PAT_PREFIX}{public_id}.{secrets.token_urlsafe(32)}"
            row = MCPPersonalToken(
                id=public_id,
                user_id=user_id,
                label=label,
                scopes=scopes,
                digest=pat_digest(credential, digest_key),
                resource=resource,
                created_at=now,
                expires_at=now + timedelta(days=expires_in_days),
            )
            session.add(row)
            append_mcp_audit_event(
                session,
                user_id,
                now,
                "issue_token",
                "succeeded",
                credential_type="pat",
                credential_id=public_id,
            )
            return _token_info(row), credential

    def revoke_mcp_tokens(self, user_id: str, token_id: str | None = None) -> bool:
        with self._session_scope() as session:
            lock_mcp_account(session, user_id)
            predicate = [MCPPersonalToken.user_id == user_id]
            if token_id is not None:
                predicate.append(MCPPersonalToken.id == token_id)
                if session.scalar(select(MCPPersonalToken.id).where(*predicate)) is None:
                    return False
            session.execute(
                update(MCPPersonalToken)
                .where(*predicate, MCPPersonalToken.revoked_at.is_(None))
                .values(revoked_at=utc_now(), revocation_audit_pending=True)
            )
        try:
            self.reconcile_mcp_revocation_audit(user_id)
        except SQLAlchemyError:
            logger.warning("MCP token revocation audit is pending after an append failure.")
        return True

    def check_mcp_credential_schema(self, *, writes: bool) -> None:
        """Check that an enabled credential or write path can see its tables."""
        with self._session_scope() as session:
            for table in (MCPAccountState, MCPPersonalToken):
                session.execute(select(table).limit(0))
            if writes:
                for table in (MCPWriteCounter, MCPWriteOperation, NoteEmbeddingJob):
                    session.execute(select(table).limit(0))
                if self.dialect == "postgresql":
                    if not session.scalar(
                        select(func.has_table_privilege("public.mcp_audit_events", "INSERT"))
                    ):
                        raise SQLAlchemyError(
                            "The gateway lacks permission to append audit events."
                        )
                else:
                    session.execute(select(MCPAuditEvent.id).limit(0))

    def resolve_mcp_token(
        self, token: str, *, digest_key: str, resource: str
    ) -> tuple[str, PersonalTokenInfo] | None:
        """Resolve only the bearer lookup ID before a user is authenticated."""
        token_id = pat_id(token)
        if token_id is None:
            return None
        now = utc_now()
        with self._session_scope() as session:
            row = session.scalar(
                select(MCPPersonalToken)
                .join(MCPAccountState, MCPAccountState.user_id == MCPPersonalToken.user_id)
                .where(
                    MCPPersonalToken.id == token_id,
                    MCPPersonalToken.resource == resource,
                    MCPPersonalToken.revoked_at.is_(None),
                    MCPPersonalToken.expires_at > now,
                    MCPAccountState.deleted_at.is_(None),
                )
            )
            if row is None or not hmac.compare_digest(row.digest, pat_digest(token, digest_key)):
                return None
            subject, info = row.user_id, _token_info(row)
            update_used_at = (
                row.last_used_at is None or row.last_used_at <= now - _LAST_USED_INTERVAL
            )

        if update_used_at:
            try:
                with self._session_scope() as session:
                    session.execute(
                        update(MCPPersonalToken)
                        .where(
                            MCPPersonalToken.user_id == subject,
                            MCPPersonalToken.id == token_id,
                            MCPPersonalToken.revoked_at.is_(None),
                            or_(
                                MCPPersonalToken.last_used_at.is_(None),
                                MCPPersonalToken.last_used_at <= now - _LAST_USED_INTERVAL,
                            ),
                        )
                        .values(last_used_at=now)
                    )
            except SQLAlchemyError:
                pass
        return subject, info
