"""add missing columns to data_source_status, executive_orders, press_events, regulatory_actions

Revision ID: a1b2c3d4e5f6
Revises: 432dbd366fd9
Create Date: 2026-04-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "432dbd366fd9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "data_source_status",
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "data_source_status",
        sa.Column("failure_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "data_source_status",
        sa.Column("is_broken", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "data_source_status",
        sa.Column("broken_since", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "data_source_status",
        sa.Column("pending_governor_name", sa.String(100), nullable=True),
    )
    op.add_column(
        "data_source_status",
        sa.Column("pending_governor_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "data_source_status",
        sa.Column("term_ended_at", sa.DateTime(), nullable=True),
    )

    op.add_column(
        "executive_orders",
        sa.Column("governor_label", sa.String(100), nullable=True),
    )

    op.add_column(
        "press_events",
        sa.Column("governor_label", sa.String(100), nullable=True),
    )

    op.add_column(
        "regulatory_actions",
        sa.Column("source_url", sa.String(500), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("regulatory_actions", "source_url")
    op.drop_column("press_events", "governor_label")
    op.drop_column("executive_orders", "governor_label")
    op.drop_column("data_source_status", "term_ended_at")
    op.drop_column("data_source_status", "pending_governor_count")
    op.drop_column("data_source_status", "pending_governor_name")
    op.drop_column("data_source_status", "broken_since")
    op.drop_column("data_source_status", "is_broken")
    op.drop_column("data_source_status", "failure_reason")
    op.drop_column("data_source_status", "consecutive_failures")
