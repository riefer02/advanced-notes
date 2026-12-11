"""Durable note embedding queue consumed by the app's embedding worker."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import uuid4

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.orm import Session

from ...database import Note, NoteEmbeddingJob
from ...lib.clock import utc_now
from ...lib.note_text import build_note_embedding_text, content_hash
from .engine import _coerce_datetime, _deserialize_tags, insert_for_session
from .mcp import lock_mcp_account

_LEASE = timedelta(minutes=2)
_MAX_FAILURES = 5
EmbeddingOutcome = Literal["obsolete", "unchanged", "stored", "retry_scheduled", "exhausted"]


@dataclass(frozen=True)
class EmbeddingClaim:
    user_id: str
    note_id: str
    content_hash: str
    lease_id: str
    attempts: int


def note_embedding_text(note) -> str:
    tags = note.tags if isinstance(note.tags, list) else _deserialize_tags(note.tags)
    return build_note_embedding_text(note.title, note.content, tags, note.summary)


def enqueue_note_embedding(session: Session, note: Note, now: datetime) -> None:
    """Keep only the newest revision, invalidating any superseded worker lease."""
    values = {
        "content_hash": content_hash(note_embedding_text(note)),
        "available_at": now,
        "attempts": 0,
        "lease_id": None,
        "failed_at": None,
    }
    statement = insert_for_session(session, NoteEmbeddingJob).values(
        user_id=note.user_id,
        note_id=note.id,
        **values,
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[NoteEmbeddingJob.user_id, NoteEmbeddingJob.note_id], set_=values
        )
    )


class NoteEmbeddingJobStorageMixin:
    def claim_note_embedding_job(self) -> EmbeddingClaim | None:
        """Lease one due job across accounts for an internal worker."""
        now = utc_now()
        key = NoteEmbeddingJob.user_id, NoteEmbeddingJob.note_id
        due = NoteEmbeddingJob.available_at <= now, NoteEmbeddingJob.failed_at.is_(None)
        candidate = select(*key).where(*due).order_by(NoteEmbeddingJob.available_at, *key).limit(1)
        if self.dialect == "postgresql":
            candidate = candidate.with_for_update(skip_locked=True)
        with self._session_scope() as session:
            row = session.execute(
                update(NoteEmbeddingJob)
                .where(*due, tuple_(*key).in_(candidate))
                .values(
                    lease_id=str(uuid4()),
                    available_at=now + _LEASE,
                    attempts=NoteEmbeddingJob.attempts + 1,
                )
                .returning(
                    *key,
                    NoteEmbeddingJob.content_hash,
                    NoteEmbeddingJob.lease_id,
                    NoteEmbeddingJob.attempts,
                )
            ).one_or_none()
            return EmbeddingClaim(*row) if row else None

    def finish_note_embedding_job(
        self, user_id: str, claim: EmbeddingClaim, *, model: str, value: str | None, succeeded: bool
    ) -> EmbeddingOutcome:
        """Store a current embedding or settle the lease."""
        with self._session_scope() as session:
            if lock_mcp_account(session, user_id).deleted_at is not None:
                return "obsolete"
            note = session.scalar(
                select(Note)
                .where(Note.user_id == user_id, Note.id == claim.note_id)
                .with_for_update()
            )
            job = session.get(NoteEmbeddingJob, (user_id, claim.note_id))
            if job is None or job.lease_id != claim.lease_id:
                return "obsolete"
            if (
                note is None
                or note.deleted_at is not None
                or (content_hash(note_embedding_text(note)) != claim.content_hash)
            ):
                session.delete(job)
                return "obsolete"
            if succeeded:
                if value is not None:
                    self._upsert_note_embedding_in_session(
                        session, user_id, note.id, model, claim.content_hash, value
                    )
                session.delete(job)
                return "stored" if value is not None else "unchanged"

            job.lease_id = None
            now = utc_now()
            if job.attempts >= _MAX_FAILURES:
                job.failed_at = now
                return "exhausted"
            job.available_at = now + timedelta(seconds=2**job.attempts * 5)
            return "retry_scheduled"

    def get_note_embedding_backlog(self) -> dict:
        """Queue depth and the age of the oldest due job.

        ``pending`` includes retries scheduled for the future; the age only
        tracks work that is due now, so a normal backoff does not look stale.
        """
        now = utc_now()
        with self._session_scope() as session:
            pending = int(
                session.query(func.count())
                .select_from(NoteEmbeddingJob)
                .filter(NoteEmbeddingJob.failed_at.is_(None))
                .scalar()
                or 0
            )
            exhausted = int(
                session.query(func.count())
                .select_from(NoteEmbeddingJob)
                .filter(NoteEmbeddingJob.failed_at.is_not(None))
                .scalar()
                or 0
            )
            oldest = (
                session.query(func.min(NoteEmbeddingJob.available_at))
                .filter(
                    NoteEmbeddingJob.failed_at.is_(None),
                    NoteEmbeddingJob.available_at <= now,
                )
                .scalar()
            )
        oldest_dt = _coerce_datetime(oldest)
        oldest_age = None
        if oldest_dt is not None:
            oldest_age = max(0, int((now - oldest_dt).total_seconds()))
        return {
            "pending": pending,
            "exhausted": exhausted,
            "oldest_pending_at": oldest_dt.isoformat() if oldest_dt else None,
            "oldest_pending_age_seconds": oldest_age,
        }
