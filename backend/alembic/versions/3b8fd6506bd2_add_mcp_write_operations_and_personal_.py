"""add MCP write operations and personal tokens

Revision ID: 3b8fd6506bd2
Revises: 111d6965b593
Create Date: 2026-12-06 18:54:09.546991

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3b8fd6506bd2"
down_revision: str | Sequence[str] | None = "111d6965b593"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "mcp_account_states",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("deleted_at", sa.TIMESTAMP(), nullable=True),
        sa.Column("clerk_deleted_at", sa.TIMESTAMP(), nullable=True),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "mcp_personal_tokens",
        sa.Column("id", sa.String(length=22), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("resource", sa.Text(), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("revoked_at", sa.TIMESTAMP(), nullable=True),
        sa.Column("last_used_at", sa.TIMESTAMP(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_mcp_personal_tokens_user_id"), "mcp_personal_tokens", ["user_id"], unique=False
    )
    op.create_table(
        "mcp_write_counters",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("window_end", sa.TIMESTAMP(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "action", "window_end"),
    )
    op.create_table(
        "mcp_write_operations",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("operation", sa.String(length=20), nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("receipt", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "operation", "key"),
    )
    op.create_index(
        "ix_mcp_write_operations_user_expiry",
        "mcp_write_operations",
        ["user_id", "expires_at"],
        unique=False,
    )
    op.create_table(
        "note_embedding_jobs",
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("note_id", sa.String(length=36), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("available_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("lease_id", sa.String(length=36), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("failed_at", sa.TIMESTAMP(), nullable=True),
        sa.ForeignKeyConstraint(["note_id"], ["notes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "note_id"),
    )
    op.create_index(
        op.f("ix_note_embedding_jobs_available_at"),
        "note_embedding_jobs",
        ["available_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_note_embedding_jobs_available_at"), table_name="note_embedding_jobs")
    op.drop_table("note_embedding_jobs")
    op.drop_index("ix_mcp_write_operations_user_expiry", table_name="mcp_write_operations")
    op.drop_table("mcp_write_operations")
    op.drop_table("mcp_write_counters")
    op.drop_index(op.f("ix_mcp_personal_tokens_user_id"), table_name="mcp_personal_tokens")
    op.drop_table("mcp_personal_tokens")
    op.drop_table("mcp_account_states")
