"""add MCP audit events

Revision ID: a8189bdfabd3
Revises: 3b8fd6506bd2
Create Date: 2026-12-07 09:47:14.832406

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a8189bdfabd3"
down_revision: str = "3b8fd6506bd2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mcp_personal_tokens",
        sa.Column(
            "revocation_audit_pending", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    pending = sa.column("revocation_audit_pending", sa.Boolean()).is_(True)
    op.create_index(
        "ix_mcp_token_pending_revocations",
        "mcp_personal_tokens",
        ["revoked_at", "id"],
        postgresql_where=pending,
        sqlite_where=pending,
    )
    op.create_table(
        "mcp_audit_events",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("occurred_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("credential_type", sa.String(16), nullable=False),
        sa.Column("credential_id", sa.String(255)),
        sa.Column("note_id", sa.String(36)),
        sa.Column("request_id", sa.String(32)),
        sa.Column("original_event_id", sa.String(32)),
    )
    op.create_index("ix_mcp_audit_user_time", "mcp_audit_events", ["user_id", "occurred_at", "id"])
    op.create_index("ix_mcp_audit_time", "mcp_audit_events", ["occurred_at", "id"])


def downgrade() -> None:
    op.drop_table("mcp_audit_events")
    op.drop_index("ix_mcp_token_pending_revocations", table_name="mcp_personal_tokens")
    op.drop_column("mcp_personal_tokens", "revocation_audit_pending")
