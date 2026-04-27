"""legislation v2: status taxonomy, sessions table, status_changed_at, data fixes

Adds the canonical bill-lifecycle plumbing required by the Legislation tab fix:

  1. New ``legislative_sessions`` table populated by the LegiScan worker.
     Tracks ``sine_die`` flag + adjournment date so the dead-bill sweeper
     can mark bills failed once their session ends.

  2. ``bills.status_changed_at`` column. Workers update this only when
     ``status`` actually moves; the 6-month archive clock counts from here
     (NOT ``last_action_date``, which can move every time a clerk re-files).

  3. Data fixes for known broken rows surfaced by the recon SQL queries:

       a. The 13 bills carrying ``status='resolution'`` (a bill TYPE, not a
          lifecycle status) are normalized to ``introduced``.
       b. The 20 federal bills still pinned to ``status='introduced'`` from
          the 114th Congress (closed Jan 2017) are flipped to ``failed``
          since their session has been adjourned ``sine die`` for years.

  4. Backfill of ``status_changed_at`` for every existing row using
     ``COALESCE(last_action_date, introduced_date, created_at)`` so the
     sweeper has a sane lower bound to work from on day 1.

The data-fix UPDATEs are wrapped in idempotent ``WHERE`` clauses so re-running
the migration on a partially-corrected DB is safe.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8b9c0d1e2f3"
down_revision: str | None = "f6a7b8c9d0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "legislative_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "jurisdiction_id",
            sa.Integer(),
            sa.ForeignKey("jurisdictions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_id", sa.String(length=100), nullable=False),
        sa.Column("session_name", sa.String(length=255), nullable=True),
        sa.Column("year_start", sa.Integer(), nullable=True),
        sa.Column("year_end", sa.Integer(), nullable=True),
        sa.Column(
            "sine_die",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("prior", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("special", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("session_tag", sa.String(length=100), nullable=True),
        sa.Column("session_title", sa.String(length=255), nullable=True),
        sa.Column("adjourned_at", sa.DateTime(), nullable=True),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "jurisdiction_id",
            "session_id",
            "source",
            name="uq_legislative_sessions_juris_session_source",
        ),
    )
    op.create_index(
        "ix_legislative_sessions_jurisdiction_id",
        "legislative_sessions",
        ["jurisdiction_id"],
    )
    op.create_index(
        "ix_legislative_sessions_sine_die",
        "legislative_sessions",
        ["sine_die"],
    )

    op.add_column(
        "bills",
        sa.Column("status_changed_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_bills_status_changed_at",
        "bills",
        ["status_changed_at"],
    )

    op.execute(
        """
        UPDATE bills
        SET status_changed_at = COALESCE(last_action_date, introduced_date, created_at)
        WHERE status_changed_at IS NULL
        """
    )

    op.execute(
        """
        UPDATE bills
        SET status = 'introduced',
            status_changed_at = COALESCE(status_changed_at, last_action_date, introduced_date, created_at)
        WHERE status = 'resolution'
        """
    )

    op.execute(
        """
        UPDATE bills b
        SET status = 'failed',
            status_changed_at = COALESCE(b.last_action_date, b.introduced_date, b.created_at)
        FROM jurisdictions j
        WHERE b.jurisdiction_id = j.id
          AND j.abbreviation = 'US'
          AND b.status IN ('introduced', 'n/a')
          AND b.session = '114'
        """
    )


def downgrade() -> None:
    op.drop_index("ix_bills_status_changed_at", table_name="bills")
    op.drop_column("bills", "status_changed_at")

    op.drop_index("ix_legislative_sessions_sine_die", table_name="legislative_sessions")
    op.drop_index(
        "ix_legislative_sessions_jurisdiction_id",
        table_name="legislative_sessions",
    )
    op.drop_table("legislative_sessions")
