"""widen organizations.abbreviation from VARCHAR(20) to VARCHAR(200)

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-04-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "organizations",
        "abbreviation",
        existing_type=sa.VARCHAR(20),
        type_=sa.VARCHAR(200),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "organizations",
        "abbreviation",
        existing_type=sa.VARCHAR(200),
        type_=sa.VARCHAR(20),
        existing_nullable=True,
    )
