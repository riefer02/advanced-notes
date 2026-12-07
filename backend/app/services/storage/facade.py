"""NoteStorage facade: composes all feature mixins into a single class."""

from __future__ import annotations

from .account import AccountStorageMixin
from .analytics import AnalyticsStorageMixin
from .audio import AudioStorageMixin
from .embedding_jobs import NoteEmbeddingJobStorageMixin
from .embeddings import EmbeddingStorageMixin
from .engine import StorageEngine
from .mcp import MCPTokenStorageMixin
from .mcp_audit import MCPAuditStorageMixin
from .mcp_writes import MCPWriteStorageMixin
from .meals import MealStorageMixin
from .notes import NoteStorageMixin
from .notifications import NotificationStorageMixin
from .ops import OpsStorageMixin
from .settings import SettingsStorageMixin
from .sharing import SharingStorageMixin
from .todos import TodoStorageMixin
from .vinyl import VinylStorageMixin


class NoteStorage(
    AccountStorageMixin,
    AnalyticsStorageMixin,
    MCPAuditStorageMixin,
    MCPTokenStorageMixin,
    MCPWriteStorageMixin,
    NoteStorageMixin,
    AudioStorageMixin,
    EmbeddingStorageMixin,
    NoteEmbeddingJobStorageMixin,
    TodoStorageMixin,
    MealStorageMixin,
    VinylStorageMixin,
    SharingStorageMixin,
    SettingsStorageMixin,
    NotificationStorageMixin,
    OpsStorageMixin,
    StorageEngine,
):
    """
    SQLAlchemy-based storage facade used by Flask routes and services.

    This is the primary data access layer for the application. All methods
    enforce user isolation by requiring `user_id` as the first parameter.

    Composed from feature-specific mixins for maintainability:
    - AccountStorageMixin: storage-key inventory and full account purge
    - AnalyticsStorageMixin: self-hosted product analytics events
    - MCPAuditStorageMixin: account-scoped MCP activity history
    - NoteStorageMixin: Note CRUD, folders, tags, search
    - AudioStorageMixin: Audio clip lifecycle
    - EmbeddingStorageMixin: Embeddings, semantic search, hybrid retrieval
    - TodoStorageMixin: Todo CRUD
    - MealStorageMixin: Meal tracking, calendar
    - VinylStorageMixin: Vinyl collection, images, tracks
    - SharingStorageMixin: Profiles, friendships, resource shares
    - SettingsStorageMixin: User settings, digests, ask history, feedback
    - NotificationStorageMixin: Admin email outbox
    - OpsStorageMixin: Ops events, heartbeats, outbox health
    - StorageEngine: Connection management, session scoping
    """

    pass
