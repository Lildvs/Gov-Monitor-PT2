"""phase B.0: federal guidance feeds expansion — schema groundwork

Adds:
  * organization_feeds.parser_config (JSONB) — per-feed parser knobs
    (selectors, pagination tokens, rate-limit overrides, content-shape hints).
    The existing ``feed_type`` column already accepts arbitrary discriminator
    strings so no enum widening is needed here, but we standardize on
    ``rss``, ``atom``, ``json_api``, ``html``, ``sitemap`` going forward.
  * guidance_documents.external_id (str, indexed) — agency-assigned identifier
    such as a CISA advisory ID (``AA26-001A``), an OSHA letter number,
    an OCC bulletin number (``OCC 2026-12``), or an FDA docket
    (``FDA-2026-D-0001``). Distinct from ``source_id`` which is our
    SHA-derived dedup key.
  * guidance_documents.document_type (str, indexed) — coarse taxonomy:
    ``advisory``, ``alert``, ``bulletin``, ``guidance``, ``memo``,
    ``letter_of_interpretation``, ``rule_interpretation``, ``policy``.
    Complements the free-form ``category`` column.
  * guidance_documents.publication_date (datetime, indexed) — when the
    agency *published* the document. Distinct from ``effective_date``
    (when it takes effect) and ``created_at`` (when we scraped it).
    Many guidance docs are published with a future effective date or
    have no effective date at all (advisories), so the two columns
    must remain orthogonal.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e5f6a7b8c9d0"
down_revision: str | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organization_feeds",
        sa.Column(
            "parser_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )

    op.add_column(
        "guidance_documents",
        sa.Column("external_id", sa.String(length=200), nullable=True),
    )
    op.create_index(
        "ix_guidance_documents_external_id",
        "guidance_documents",
        ["external_id"],
    )

    op.add_column(
        "guidance_documents",
        sa.Column("document_type", sa.String(length=50), nullable=True),
    )
    op.create_index(
        "ix_guidance_documents_document_type",
        "guidance_documents",
        ["document_type"],
    )

    op.add_column(
        "guidance_documents",
        sa.Column("publication_date", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_guidance_documents_publication_date",
        "guidance_documents",
        ["publication_date"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_guidance_documents_publication_date", table_name="guidance_documents",
    )
    op.drop_column("guidance_documents", "publication_date")

    op.drop_index(
        "ix_guidance_documents_document_type", table_name="guidance_documents",
    )
    op.drop_column("guidance_documents", "document_type")

    op.drop_index(
        "ix_guidance_documents_external_id", table_name="guidance_documents",
    )
    op.drop_column("guidance_documents", "external_id")

    op.drop_column("organization_feeds", "parser_config")
