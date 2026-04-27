"""add event-date columns: executive_orders.publication_date, regulatory_actions.effective_date, contract_awards.posted_date

Phase A.4 of date-extraction overhaul. Lets workers preserve distinct
government-action date semantics instead of overloading existing columns.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "executive_orders",
        sa.Column("publication_date", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_executive_orders_publication_date",
        "executive_orders",
        ["publication_date"],
    )

    op.add_column(
        "regulatory_actions",
        sa.Column("effective_date", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_regulatory_actions_effective_date",
        "regulatory_actions",
        ["effective_date"],
    )

    op.add_column(
        "contract_awards",
        sa.Column("posted_date", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_contract_awards_posted_date",
        "contract_awards",
        ["posted_date"],
    )


def downgrade() -> None:
    op.drop_index("ix_contract_awards_posted_date", table_name="contract_awards")
    op.drop_column("contract_awards", "posted_date")

    op.drop_index("ix_regulatory_actions_effective_date", table_name="regulatory_actions")
    op.drop_column("regulatory_actions", "effective_date")

    op.drop_index("ix_executive_orders_publication_date", table_name="executive_orders")
    op.drop_column("executive_orders", "publication_date")
