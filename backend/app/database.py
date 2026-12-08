"""
Central SQLAlchemy models and session utilities.

These definitions power both Alembic migrations and runtime ORM queries.
"""

import logging
import os
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import (
    JSON,
    TIMESTAMP,
    Boolean,
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    create_engine,
    event,
    false,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql import func
from sqlalchemy.types import TypeDecorator, UserDefinedType

from .config import Config

logger = logging.getLogger(__name__)

Base = declarative_base()

_engine: Engine | None = None
_SessionFactory: sessionmaker | None = None


class MCPAccountState(Base):
    __tablename__ = "mcp_account_states"

    user_id = Column(String(255), primary_key=True)
    deleted_at = Column(TIMESTAMP, nullable=True)
    clerk_deleted_at = Column(TIMESTAMP, nullable=True)


class MCPPersonalToken(Base):
    __tablename__ = "mcp_personal_tokens"

    id = Column(String(22), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    label = Column(String(80), nullable=False)
    digest = Column(String(64), nullable=False)
    resource = Column(Text, nullable=False)
    scopes = Column(JSON, nullable=False)
    created_at = Column(TIMESTAMP, nullable=False)
    expires_at = Column(TIMESTAMP, nullable=False)
    revoked_at = Column(TIMESTAMP, nullable=True)
    revocation_audit_pending = Column(Boolean, nullable=False, server_default=false())
    last_used_at = Column(TIMESTAMP, nullable=True)

    __table_args__ = (
        Index(
            "ix_mcp_token_pending_revocations", "revoked_at", "id",
            postgresql_where=revocation_audit_pending.is_(True),
            sqlite_where=revocation_audit_pending.is_(True),
        ),
    )


class MCPAuditEvent(Base):
    """Account-scoped history of MCP credential and note changes."""

    __tablename__ = "mcp_audit_events"

    id = Column(String(32), primary_key=True)
    user_id = Column(String(255), nullable=False)
    occurred_at = Column(TIMESTAMP, nullable=False)
    action = Column(String(32), nullable=False)
    outcome = Column(String(16), nullable=False)
    credential_type = Column(String(16), nullable=False)
    # Keep the reference when the token expires or the note is purged.
    credential_id = Column(String(255), nullable=True)
    note_id = Column(String(36), nullable=True)
    request_id = Column(String(32), nullable=True)
    original_event_id = Column(String(32), nullable=True)

    __table_args__ = (
        Index("ix_mcp_audit_user_time", "user_id", "occurred_at", "id"),
        Index("ix_mcp_audit_time", "occurred_at", "id"),
    )


class MCPWriteOperation(Base):
    __tablename__ = "mcp_write_operations"

    user_id = Column(String(255), primary_key=True)
    operation = Column(String(20), primary_key=True)
    key = Column(String(128), primary_key=True)
    fingerprint = Column(String(64), nullable=False)
    receipt = Column(JSON, nullable=False)
    expires_at = Column(TIMESTAMP, nullable=False)

    __table_args__ = (Index("ix_mcp_write_operations_user_expiry", "user_id", "expires_at"),)


class MCPWriteCounter(Base):
    __tablename__ = "mcp_write_counters"

    user_id = Column(String(255), primary_key=True)
    action = Column(String(20), primary_key=True)
    window_end = Column(TIMESTAMP, primary_key=True)
    count = Column(Integer, nullable=False)


class NoteEmbeddingJob(Base):
    __tablename__ = "note_embedding_jobs"

    user_id = Column(String(255), primary_key=True)
    note_id = Column(String(36), ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True)
    content_hash = Column(String(64), nullable=False)
    available_at = Column(TIMESTAMP, nullable=False, index=True)
    lease_id = Column(String(36), nullable=True)
    attempts = Column(Integer, nullable=False)
    failed_at = Column(TIMESTAMP, nullable=True)


class Note(Base):
    """
    Notes table with user isolation.
    
    Schema supports both SQLite (dev) and PostgreSQL (prod).
    """
    __tablename__ = "notes"
    
    # Core fields
    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)  # Clerk user ID
    title = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    folder_path = Column(Text, nullable=False, index=True)
    # Set by the storage layer; folder_path stays the compatibility cache.
    folder_id = Column(
        String(36), ForeignKey("folders.id", ondelete="SET NULL"), nullable=True
    )
    
    # Tags - stored as JSON/JSONB
    tags = Column(Text, nullable=True)  # JSON string for SQLite, JSONB for PostgreSQL
    
    # Timestamps
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now())
    
    # Metadata
    word_count = Column(Integer, default=0)
    summary = Column(Text, nullable=True)
    confidence = Column(Float, nullable=True)
    transcription_duration = Column(Float, nullable=True)
    model_version = Column(String(50), nullable=True)

    # Provenance and lifecycle
    source = Column(String(20), nullable=False, server_default="audio")  # audio|manual|import
    language = Column(String(10), nullable=True)
    version = Column(Integer, nullable=False, server_default="1")
    pinned_at = Column(TIMESTAMP, nullable=True)
    archived_at = Column(TIMESTAMP, nullable=True)
    deleted_at = Column(TIMESTAMP, nullable=True)

    # Indexes
    __table_args__ = (
        Index('idx_notes_user_id', 'user_id'),
        Index('idx_notes_user_folder', 'user_id', 'folder_path'),
        Index('idx_notes_user_created', 'user_id', 'created_at'),
        Index('idx_notes_user_updated', 'user_id', 'updated_at'),
        Index(
            'idx_notes_user_visibility',
            'user_id',
            'deleted_at',
            'archived_at',
            'updated_at',
        ),
        Index('idx_notes_user_pinned', 'user_id', 'pinned_at'),
    )


class NoteRevision(Base):
    """Immutable snapshot of a note before an edit."""

    __tablename__ = "note_revisions"

    id = Column(String(36), primary_key=True)
    note_id = Column(
        String(36),
        ForeignKey("notes.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(String(255), nullable=False)
    version = Column(Integer, nullable=False)
    title = Column(Text, nullable=False)
    summary = Column(Text, nullable=True)
    content = Column(Text, nullable=False)
    folder_path = Column(Text, nullable=False)
    tags = Column(Text, nullable=True)
    word_count = Column(Integer, nullable=False, server_default="0")
    edit_source = Column(String(20), nullable=False, server_default="user")
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("note_id", "version", name="uq_note_revisions_note_version"),
        Index("idx_note_revisions_user_created", "user_id", "created_at"),
        Index("idx_note_revisions_note", "note_id", "version"),
    )


class Tag(Base):
    """Normalized per-user tag. `name_norm` is the case-insensitive identity."""

    __tablename__ = "tags"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False)
    name = Column(String(100), nullable=False)
    name_norm = Column(String(100), nullable=False)
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "name_norm", name="uq_tags_user_name_norm"),
        Index("idx_tags_user_name", "user_id", "name"),
    )


class NoteTag(Base):
    """Join table between notes and normalized tags."""

    __tablename__ = "note_tags"

    note_id = Column(
        String(36),
        ForeignKey("notes.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tag_id = Column(
        String(36),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id = Column(String(255), nullable=False)

    __table_args__ = (
        Index("idx_note_tags_user_tag", "user_id", "tag_id"),
        Index("idx_note_tags_tag_note", "tag_id", "note_id"),
    )


class Folder(Base):
    """Per-user folder entity. `notes.folder_path` remains the read cache."""

    __tablename__ = "folders"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False)
    path = Column(String(500), nullable=False)
    name = Column(String(255), nullable=False)
    parent_path = Column(String(500), nullable=True)
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("user_id", "path", name="uq_folders_user_path"),
        Index("idx_folders_user_path", "user_id", "path"),
    )


class Transcript(Base):
    """Raw ASR output, kept separate from the note body."""

    __tablename__ = "transcripts"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False)
    note_id = Column(
        String(36), ForeignKey("notes.id", ondelete="CASCADE"), nullable=True
    )
    audio_clip_id = Column(
        String(36), ForeignKey("audio_clips.id", ondelete="SET NULL"), nullable=True
    )
    text = Column(Text, nullable=False)
    language = Column(String(20), nullable=True)
    model = Column(String(100), nullable=True)
    duration_seconds = Column(Float, nullable=True)
    confidence = Column(Float, nullable=True)
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_transcripts_user_note", "user_id", "note_id"),
        Index("idx_transcripts_audio_clip", "audio_clip_id"),
    )


class Digest(Base):
    """
    Digest table for storing generated summaries of notes.
    """
    __tablename__ = "digests"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    content = Column(Text, nullable=False)
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index('idx_digests_user_id', 'user_id'),
        Index('idx_digests_user_created', 'user_id', 'created_at'),
    )


class AskHistory(Base):
    """
    Persisted history of Ask Notes queries/results (compact form), with user isolation.
    """

    __tablename__ = "ask_history"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)

    query = Column(Text, nullable=False)
    query_plan_json = Column(Text, nullable=False)
    answer_markdown = Column(Text, nullable=False)
    cited_note_ids_json = Column(Text, nullable=False)
    source_scores_json = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_ask_history_user_id", "user_id"),
        Index("idx_ask_history_user_created", "user_id", "created_at"),
    )


class _PGVector(UserDefinedType):
    """pgvector column type (declared without adding third-party dependencies)."""

    def __init__(self, dims: int):
        self.dims = dims

    def get_col_spec(self, **kw):
        return f"vector({self.dims})"


class VectorEmbedding(TypeDecorator):
    """
    Cross-dialect embedding type:
    - SQLite: stored as TEXT (JSON list of floats)
    - Postgres: stored as pgvector vector(dims)
    """

    impl = Text
    cache_ok = True

    def __init__(self, dims: int, **kwargs):
        super().__init__(**kwargs)
        self.dims = dims

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_PGVector(self.dims))
        return dialect.type_descriptor(Text())


class NoteEmbedding(Base):
    """
    Embeddings for semantic search, with user isolation.
    """

    __tablename__ = "note_embeddings"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    note_id = Column(String(36), nullable=False, index=True)

    embedding_model = Column(String(100), nullable=False)
    content_hash = Column(String(64), nullable=False)
    embedding = Column(VectorEmbedding(1536), nullable=False)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "note_id",
            "embedding_model",
            name="uq_note_embeddings_user_note_model",
        ),
        Index("idx_note_embeddings_user_note", "user_id", "note_id"),
        Index("idx_note_embeddings_user_model", "user_id", "embedding_model"),
        Index("idx_note_embeddings_user_updated", "user_id", "updated_at"),
    )


class AudioClip(Base):
    """
    Audio clip metadata (bytes stored in S3/object storage; metadata stored here), with user isolation.
    """

    __tablename__ = "audio_clips"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)

    # Optional association to a note. For v1 we treat the most-recent clip for a note as its "primary".
    note_id = Column(String(36), nullable=True, index=True)

    # Object storage location.
    bucket = Column(String(255), nullable=True)
    storage_key = Column(Text, nullable=False)

    # Media metadata.
    mime_type = Column(String(100), nullable=False)
    bytes = Column(Integer, nullable=False)
    duration_ms = Column(Integer, nullable=True)

    # Simple lifecycle state: pending (upload not completed) / ready (playable) / failed.
    status = Column(String(20), nullable=False, server_default="pending")

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_audio_clips_user_id", "user_id"),
        Index("idx_audio_clips_user_note", "user_id", "note_id"),
        Index("idx_audio_clips_user_created", "user_id", "created_at"),
    )


class UserSettings(Base):
    """
    User settings for preferences like auto-accept todos.
    """

    __tablename__ = "user_settings"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, unique=True, index=True)

    # Todo extraction behavior
    auto_accept_todos = Column(Boolean, nullable=False, server_default="0")

    # Preferred transcription languages, stored as a JSON list of ISO codes.
    transcription_languages = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (Index("idx_user_settings_user_id", "user_id"),)


class Todo(Base):
    """
    Todos extracted from notes or created manually.
    Status: suggested (needs user review), accepted (active todo), completed (done).
    """

    __tablename__ = "todos"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)

    # Optional FK to source note. Nullable for manual todos or if note was deleted.
    note_id = Column(String(36), ForeignKey("notes.id", ondelete="SET NULL"), nullable=True, index=True)

    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)

    # Status: suggested | accepted | completed
    status = Column(String(20), nullable=False, server_default="suggested")

    # AI extraction metadata
    confidence = Column(Float, nullable=True)
    extraction_context = Column(Text, nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )
    completed_at = Column(TIMESTAMP, nullable=True)

    __table_args__ = (
        Index("idx_todos_user_id", "user_id"),
        Index("idx_todos_user_status", "user_id", "status"),
        Index("idx_todos_user_note", "user_id", "note_id"),
        Index("idx_todos_user_created", "user_id", "created_at"),
    )


class MealEntry(Base):
    """
    Meal entries recorded via voice transcription.
    """

    __tablename__ = "meal_entries"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)

    # Meal type: breakfast, lunch, dinner, snack
    meal_type = Column(String(20), nullable=False)
    meal_date = Column(Date, nullable=False, index=True)
    meal_time = Column(Time, nullable=True)

    # Transcription data
    transcription = Column(Text, nullable=False)

    # AI extraction metadata
    confidence = Column(Float, nullable=True)
    transcription_duration = Column(Float, nullable=True)
    model_version = Column(String(50), nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("idx_meal_entries_user_id", "user_id"),
        Index("idx_meal_entries_user_date", "user_id", "meal_date"),
        Index("idx_meal_entries_user_type", "user_id", "meal_type"),
        Index("idx_meal_entries_user_created", "user_id", "created_at"),
    )


class MealItem(Base):
    """
    Individual food items within a meal entry.
    """

    __tablename__ = "meal_items"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    meal_entry_id = Column(
        String(36),
        ForeignKey("meal_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    portion = Column(String(100), nullable=True)

    # AI extraction confidence
    confidence = Column(Float, nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_meal_items_user_id", "user_id"),
        Index("idx_meal_items_meal_entry", "meal_entry_id"),
    )


class MealEmbedding(Base):
    """
    Embeddings for meal semantic search and dietary pattern analysis.
    """

    __tablename__ = "meal_embeddings"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    meal_entry_id = Column(String(36), nullable=False, index=True)

    embedding_model = Column(String(100), nullable=False)
    content_hash = Column(String(64), nullable=False)
    embedding = Column(VectorEmbedding(1536), nullable=False)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "meal_entry_id",
            "embedding_model",
            name="uq_meal_embeddings_user_meal_model",
        ),
        Index("idx_meal_embeddings_user_meal", "user_id", "meal_entry_id"),
        Index("idx_meal_embeddings_user_model", "user_id", "embedding_model"),
    )


class TokenUsage(Base):
    """
    Individual API usage records for tracking and billing.
    """

    __tablename__ = "token_usage"

    id = Column(String(36), primary_key=True)
    # Indexed by the explicitly named indexes in __table_args__; no index=True
    # here, which would create a second, redundantly named index.
    user_id = Column(String(255), nullable=False)

    # Service type: transcription, categorization, embedding, chat, summarization
    service_type = Column(String(50), nullable=False)
    model = Column(String(100), nullable=False)

    # Token counts (for chat/completion APIs)
    prompt_tokens = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)

    # Audio-specific (for transcription)
    audio_duration_seconds = Column(Float, nullable=True)

    # Provider round-trip time; null for rows recorded before this existed.
    latency_ms = Column(Float, nullable=True)

    # Request context
    endpoint = Column(String(100), nullable=True)

    # Cost tracking
    estimated_cost_usd = Column(Float, nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_token_usage_user_id", "user_id"),
        Index("idx_token_usage_user_created", "user_id", "created_at"),
        Index("idx_token_usage_user_service", "user_id", "service_type"),
    )


class UsageQuota(Base):
    """
    Per-user usage limits (for rate limiting and future billing tiers).
    """

    __tablename__ = "usage_quotas"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, unique=True)

    # User tier (free, pro, etc.)
    tier = Column(String(50), nullable=False, server_default="free")

    # Monthly limits
    transcription_minutes_limit = Column(Integer, nullable=False, server_default="100")
    ai_calls_limit = Column(Integer, nullable=False, server_default="500")
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (Index("idx_usage_quotas_user_id", "user_id"),)


class UsageCounter(Base):
    """Monthly usage counter, one row per user/service/period.

    Keeps quota checks O(1) instead of scanning every token_usage row for the
    month. `token_usage` remains the immutable audit log.
    """

    __tablename__ = "usage_counters"

    user_id = Column(String(255), primary_key=True)
    period_start = Column(Date, primary_key=True)
    service_type = Column(String(50), primary_key=True)
    # Minutes for transcription; call count for AI services.
    units = Column(Float, nullable=False, server_default="0")
    estimated_cost_usd = Column(Float, nullable=False, server_default="0")
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("idx_usage_counters_user_period", "user_id", "period_start"),
    )


class EmailOutbox(Base):
    """Durable queue of admin notification emails.

    Rows are written in the request path (cheap) and delivered by a
    background worker with retries, so SES latency never blocks a user
    request and a transient failure is not lost.
    """

    __tablename__ = "email_outbox"

    id = Column(String(36), primary_key=True)
    # Unique per logical event; makes enqueue idempotent across workers and
    # restarts (feedback id, user id, billing period, error fingerprint).
    dedupe_key = Column(String(255), nullable=False, unique=True)
    to_address = Column(String(320), nullable=False)
    subject = Column(String(255), nullable=False)
    body = Column(Text, nullable=False)

    status = Column(String(20), nullable=False, server_default="pending")  # pending/sending/sent/failed
    attempts = Column(Integer, nullable=False, server_default="0")
    last_error = Column(Text, nullable=True)
    next_attempt_at = Column(TIMESTAMP, nullable=True)
    # When a worker claims the row. Used to reclaim rows stranded by a crash.
    claimed_at = Column(TIMESTAMP, nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    sent_at = Column(TIMESTAMP, nullable=True)

    __table_args__ = (
        Index("idx_email_outbox_status_next", "status", "next_attempt_at"),
    )


class EmailEvent(Base):
    """Delivery events reported by SES through SNS (bounce/complaint)."""

    __tablename__ = "email_events"

    id = Column(String(36), primary_key=True)
    sns_message_id = Column(String(255), nullable=False, unique=True)
    event_type = Column(String(50), nullable=False)  # Bounce / Complaint / Delivery
    subtype = Column(String(50), nullable=True)  # Permanent / Transient / feedback type
    recipients = Column(Text, nullable=False)  # comma-separated addresses
    detail = Column(Text, nullable=True)  # raw SNS message JSON

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_email_events_type_created", "event_type", "created_at"),
    )


class Feedback(Base):
    """
    User feedback submissions (bug reports, feature requests, general feedback).
    """

    __tablename__ = "feedback"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)

    # Feedback type: bug, feature, general
    feedback_type = Column(String(50), nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    rating = Column(Integer, nullable=True)  # 1-5 optional

    # Future email integration stub
    email_sent = Column(Boolean, nullable=False, server_default="0")

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_feedback_user_id", "user_id"),
        Index("idx_feedback_created", "created_at"),
    )


class ProblemReport(Base):
    """
    Durable record of a user-submitted "report a problem" message.

    Unlike the email outbox, this row is committed before any notification is
    attempted, so a broken mail path can never lose a report.
    """

    __tablename__ = "problem_reports"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=True)
    message = Column(Text, nullable=True)
    page = Column(String(500), nullable=True)
    contact_email = Column(String(320), nullable=True)
    ip = Column(String(64), nullable=True)
    user_agent = Column(String(300), nullable=True)
    status = Column(String(30), nullable=False, server_default="new")
    notified_at = Column(TIMESTAMP, nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_problem_reports_user_id", "user_id"),
        Index("idx_problem_reports_status_created", "status", "created_at"),
        Index("idx_problem_reports_created", "created_at"),
    )


class AnalyticsEvent(Base):
    """Privacy-friendly product analytics event.

    Deliberately minimal: no IP address, user agent, referrer, or free-text
    content. ``properties_json`` is constrained at the API edge to IDs, enums,
    and counts so the table cannot become a shadow copy of user content.
    """

    __tablename__ = "analytics_events"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    name = Column(String(64), nullable=False)
    properties_json = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_analytics_events_user_created", "user_id", "created_at"),
        Index("idx_analytics_events_name_created", "name", "created_at"),
    )


class ServiceHeartbeat(Base):
    """Last-seen timestamp for a background component (worker, digest job)."""

    __tablename__ = "service_heartbeats"

    name = Column(String(64), primary_key=True)
    last_seen_at = Column(TIMESTAMP, nullable=False)
    detail = Column(Text, nullable=True)


class OpsEvent(Base):
    """Durable operational event (server error or degraded dependency).

    This is the queryable record behind /api/admin/ops/summary and the daily
    ops digest. It is intentionally separate from the email outbox so a broken
    mail path still leaves an auditable trail.
    """

    __tablename__ = "ops_events"

    id = Column(String(36), primary_key=True)
    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    environment = Column(String(50), nullable=True)
    release = Column(String(100), nullable=True)
    request_id = Column(String(64), nullable=True)
    method = Column(String(10), nullable=True)
    # Route template (e.g. /notes/<note_id>), not the raw path, so one broken
    # session cannot create an alert per note id.
    route = Column(String(255), nullable=True)
    path = Column(String(500), nullable=True)
    status = Column(Integer, nullable=False, server_default="500")
    error_type = Column(String(100), nullable=True)
    message = Column(Text, nullable=True)
    traceback = Column(Text, nullable=True)
    user_id = Column(String(255), nullable=True)
    fingerprint = Column(String(255), nullable=False)

    __table_args__ = (
        Index("idx_ops_events_created", "created_at"),
        Index("idx_ops_events_fingerprint_created", "fingerprint", "created_at"),
        Index("idx_ops_events_status_created", "status", "created_at"),
    )


class VinylRecord(Base):
    """
    Vinyl record metadata with user isolation.
    """

    __tablename__ = "vinyl_records"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)

    artist = Column(String(500), nullable=False)
    album_title = Column(String(500), nullable=False)
    release_year = Column(Integer, nullable=True)
    genre = Column(Text, nullable=True)  # JSON array
    label = Column(String(255), nullable=True)
    catalog_number = Column(String(100), nullable=True)
    format = Column(String(50), nullable=True)  # LP, 7", 10", 12"
    pressing_country = Column(String(100), nullable=True)
    color = Column(String(100), nullable=True)
    condition = Column(String(50), nullable=True)  # Mint/VG+/VG/G+/G/Fair/Poor
    notes = Column(Text, nullable=True)

    extraction_status = Column(String(20), nullable=False, server_default="manual")
    extraction_confidence = Column(Float, nullable=True)
    cover_image_id = Column(String(36), nullable=True)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("idx_vinyl_records_user_id", "user_id"),
        Index("idx_vinyl_records_user_artist", "user_id", "artist"),
        Index("idx_vinyl_records_user_created", "user_id", "created_at"),
    )


class VinylImage(Base):
    """
    Images associated with a vinyl record (front cover, back cover, label, etc.).
    """

    __tablename__ = "vinyl_images"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    vinyl_record_id = Column(
        String(36),
        ForeignKey("vinyl_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    image_type = Column(String(50), nullable=False)  # front_cover/back_cover/label/inner_sleeve/other
    storage_key = Column(Text, nullable=False)
    mime_type = Column(String(100), nullable=False)
    bytes = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, server_default="pending")

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_vinyl_images_user_id", "user_id"),
        Index("idx_vinyl_images_record", "vinyl_record_id"),
    )


class VinylTrack(Base):
    """
    Individual tracks on a vinyl record.
    """

    __tablename__ = "vinyl_tracks"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    vinyl_record_id = Column(
        String(36),
        ForeignKey("vinyl_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    side = Column(String(10), nullable=True)  # A, B, C, D
    position = Column(Integer, nullable=True)
    title = Column(String(500), nullable=False)
    duration = Column(String(20), nullable=True)  # "3:45" format

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_vinyl_tracks_user_id", "user_id"),
        Index("idx_vinyl_tracks_record", "vinyl_record_id"),
    )


class VinylEmbedding(Base):
    """
    Embeddings for semantic search over vinyl collection.
    """

    __tablename__ = "vinyl_embeddings"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, index=True)
    vinyl_record_id = Column(String(36), nullable=False, index=True)

    embedding_model = Column(String(100), nullable=False)
    content_hash = Column(String(64), nullable=False)
    embedding = Column(VectorEmbedding(1536), nullable=False)

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "vinyl_record_id",
            "embedding_model",
            name="uq_vinyl_embeddings_user_record_model",
        ),
        Index("idx_vinyl_embeddings_user_record", "user_id", "vinyl_record_id"),
        Index("idx_vinyl_embeddings_user_model", "user_id", "embedding_model"),
    )


# ============================================================================
# SHARING & COLLABORATION TABLES
# ============================================================================


class UserProfile(Base):
    """User profile for sharing features (display name, discoverability)."""

    __tablename__ = "user_profiles"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(255), nullable=False, unique=True)
    display_name = Column(String(255), nullable=False)
    username = Column(String(30), nullable=True)
    email = Column(String(255), nullable=True)
    avatar_url = Column(Text, nullable=True)
    avatar_storage_key = Column(String(512), nullable=True)
    bio = Column(Text, nullable=True)
    discoverable = Column(Boolean, nullable=False, server_default="1")

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("idx_user_profiles_user_id", "user_id", unique=True),
        Index("idx_user_profiles_username", "username", unique=True),
        Index("idx_user_profiles_email", "email"),
        Index("idx_user_profiles_display_name", "display_name"),
    )


class Friendship(Base):
    """Friend connections between users (request/accept flow)."""

    __tablename__ = "friendships"

    id = Column(String(36), primary_key=True)
    requester_id = Column(String(255), nullable=False)
    addressee_id = Column(String(255), nullable=False)
    # Normalized unordered pair: "low|high". Nullable so the previous release
    # can still insert during a rollback (NULLs are distinct in a unique index).
    pair_key = Column(String(512), nullable=True)
    status = Column(String(20), nullable=False, server_default="pending")

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("idx_friendships_requester", "requester_id"),
        Index("idx_friendships_addressee", "addressee_id"),
        Index(
            "idx_friendships_pair",
            "requester_id",
            "addressee_id",
            unique=True,
        ),
        Index("idx_friendships_pair_key", "pair_key", unique=True,
              postgresql_where=text("pair_key IS NOT NULL"),
              sqlite_where=text("pair_key IS NOT NULL")),
        Index("idx_friendships_addressee_status", "addressee_id", "status"),
    )


class ResourceShare(Base):
    """Per-resource-type sharing grants between users."""

    __tablename__ = "resource_shares"

    id = Column(String(36), primary_key=True)
    owner_id = Column(String(255), nullable=False)
    shared_with_id = Column(String(255), nullable=False)
    resource_type = Column(String(50), nullable=False)
    # NULL = the whole collection/calendar (backward compatible).
    resource_id = Column(String(36), nullable=True)
    # resource_id or "" for a collection-wide share; keeps uniqueness portable
    # across SQLite and Postgres (NULLs are distinct in a unique index).
    resource_key = Column(String(64), nullable=False, server_default="")
    permission = Column(String(20), nullable=False, server_default="view")
    status = Column(String(20), nullable=False, server_default="pending")

    created_at = Column(TIMESTAMP, nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("idx_resource_shares_owner", "owner_id"),
        Index("idx_resource_shares_shared_with", "shared_with_id"),
        Index(
            "idx_resource_shares_unique",
            "owner_id",
            "shared_with_id",
            "resource_type",
            "resource_key",
            unique=True,
        ),
        Index("idx_resource_shares_recipient_status", "shared_with_id", "status"),
    )


def _normalize_database_url(url: str) -> str:
    """Pin Postgres URLs to the psycopg2 driver.

    SQLAlchemy 2.1 defaults ``postgresql://`` to psycopg (v3), which this
    project does not install. Making the driver explicit keeps dev, CI, and
    production on the same DBAPI regardless of the SQLAlchemy version.
    """
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return f"postgresql+psycopg2://{url[len(prefix):]}"
    return url


def _is_production_env() -> bool:
    """Return True for deployment environments that must not use SQLite.

    Delegates to the single source of truth in ``Config`` so an explicit
    APP_ENV, a PaaS marker, and ``create_app``'s guards can never disagree.
    """
    return Config.is_production()


def get_database_url() -> str:
    """
    Get database URL from environment, defaulting to SQLite in development.

    Production/staging must provide DATABASE_URL. Set ALLOW_SQLITE=true only
    for an intentional, single-process deployment.
    """
    database_url = os.getenv("DATABASE_URL")

    if database_url:
        # PostgreSQL
        return _normalize_database_url(database_url)

    allow_sqlite = os.getenv("ALLOW_SQLITE", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }

    if _is_production_env() and not allow_sqlite:
        raise ValueError(
            "DATABASE_URL is required in production/staging. Refusing to fall "
            "back to an ephemeral SQLite file (set ALLOW_SQLITE=true only if "
            "that is intentional)."
        )

    # SQLite (development)
    from pathlib import Path

    db_path = Path(__file__).parent.parent / ".notes.db"
    logger.warning("Using SQLite database at %s", db_path)
    return f"sqlite:///{db_path}"


def get_engine():
    """Get (and lazily create) the shared SQLAlchemy engine."""
    global _engine
    if _engine is None:
        _engine = create_engine_for_url()
    return _engine


def get_session_factory() -> sessionmaker:
    """Return the configured session factory."""
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
    return _SessionFactory


@contextmanager
def get_session() -> Generator[Session, None, None]:
    """
    Provide a transactional scope around a series of operations.
    
    Example:
        with get_session() as session:
            session.query(...)
    """
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def create_engine_for_url(database_url: str | None = None) -> Engine:
    """Build a SQLAlchemy engine for the given URL (or default environment).

    Every engine gets bounded connect/pool timeouts so a stuck database cannot
    pin request workers, and a recycling window to avoid stale connections.
    """
    url = _normalize_database_url(database_url or get_database_url())

    options: dict = {
        "future": True,
        "echo": False,
        "hide_parameters": True,
        "pool_pre_ping": True,
    }

    if url.startswith("sqlite"):
        options["connect_args"] = {
            "timeout": Config.SQLITE_LOCK_TIMEOUT_SECONDS,
        }
    else:
        options.update(
            connect_args={
                "connect_timeout": Config.DB_CONNECT_TIMEOUT_SECONDS,
                "options": (
                    f"-c statement_timeout={Config.DB_STATEMENT_TIMEOUT_MS} "
                    "-c idle_in_transaction_session_timeout="
                    f"{Config.DB_IDLE_TRANSACTION_TIMEOUT_MS}"
                ),
            },
            pool_size=Config.DB_POOL_SIZE,
            max_overflow=Config.DB_MAX_OVERFLOW,
            pool_timeout=Config.DB_POOL_TIMEOUT_SECONDS,
            pool_recycle=Config.DB_POOL_RECYCLE_SECONDS,
        )

    engine = create_engine(url, **options)

    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _set_sqlite_pragmas)

    return engine


def _set_sqlite_pragmas(dbapi_connection, connection_record):
    """
    Apply SQLite pragmas for better consistency (WAL, foreign keys).
    
    This mirrors the previous manual adapter initialization logic.
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()

