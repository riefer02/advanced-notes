"""add analytics created_at index

Revision ID: 111d6965b593
Revises: s9t0u1v2w3x4
Create Date: 2026-11-30 11:07:54.761835

"""

from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "111d6965b593"
down_revision: Union[str, Sequence[str], None] = "s9t0u1v2w3x4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Index the retention cutoff and bounded admin reads."""
    op.create_index(
        "ix_analytics_events_created_at",
        "analytics_events",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_analytics_events_created_at",
        table_name="analytics_events",
    )
