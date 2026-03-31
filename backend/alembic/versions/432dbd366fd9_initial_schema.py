"""initial_schema

Revision ID: 432dbd366fd9
Revises:
Create Date: 2026-03-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "432dbd366fd9"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "jurisdictions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("abbreviation", sa.String(10), nullable=False, unique=True),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("fips_code", sa.String(2), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "organizations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("federal_register_id", sa.Integer(), nullable=True),
        sa.Column("govman_entity_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("abbreviation", sa.String(20), nullable=True),
        sa.Column("org_type", sa.String(50), nullable=False, server_default="independent_agency"),
        sa.Column("branch", sa.String(20), nullable=True),
        sa.Column("website_url", sa.String(500), nullable=True),
        sa.Column("logo_url", sa.String(500), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("budget_authority_cents", sa.BigInteger(), nullable=True),
        sa.Column("total_obligations_cents", sa.BigInteger(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_organizations_parent_id", "organizations", ["parent_id"])
    op.create_index("ix_organizations_abbreviation", "organizations", ["abbreviation"])
    op.create_index("ix_organizations_org_type", "organizations", ["org_type"])

    op.create_table(
        "organization_feeds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("feed_url", sa.String(500), nullable=False),
        sa.Column("feed_type", sa.String(20), nullable=False, server_default="rss"),
        sa.Column("content_type", sa.String(30), nullable=False, server_default="press"),
        sa.Column("poll_interval_minutes", sa.Integer(), nullable=False, server_default=sa.text("30")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_polled_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_organization_feeds_org_id", "organization_feeds", ["organization_id"])
    op.create_index("ix_organization_feeds_content_type", "organization_feeds", ["content_type"])

    op.create_table(
        "officials",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jurisdiction_id", sa.Integer(), sa.ForeignKey("jurisdictions.id"), nullable=False),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("party", sa.String(50), nullable=True),
        sa.Column("chamber", sa.String(50), nullable=True),
        sa.Column("district", sa.String(100), nullable=True),
        sa.Column("photo_url", sa.String(500), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "bills",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jurisdiction_id", sa.Integer(), sa.ForeignKey("jurisdictions.id"), nullable=False),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("bill_number", sa.String(50), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="introduced"),
        sa.Column("introduced_date", sa.DateTime(), nullable=True),
        sa.Column("last_action_date", sa.DateTime(), nullable=True),
        sa.Column("chamber", sa.String(50), nullable=True),
        sa.Column("session", sa.String(100), nullable=True),
        sa.Column("subjects", sa.Text(), nullable=True),
        sa.Column("full_text_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_bills_jurisdiction_id", "bills", ["jurisdiction_id"])
    op.create_index("ix_bills_status", "bills", ["status"])
    op.execute(
        "CREATE INDEX ix_bills_title_summary_fts ON bills USING gin ("
        "to_tsvector('english', coalesce(title, '') || ' ' || coalesce(summary, '')))"
    )

    op.create_table(
        "bill_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bill_id", sa.Integer(), sa.ForeignKey("bills.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action_date", sa.DateTime(), nullable=True),
        sa.Column("action_type", sa.String(100), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("chamber", sa.String(50), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "bill_sponsors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bill_id", sa.Integer(), sa.ForeignKey("bills.id", ondelete="CASCADE"), nullable=False),
        sa.Column("official_id", sa.Integer(), sa.ForeignKey("officials.id"), nullable=True),
        sa.Column("sponsor_type", sa.String(50), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "bill_action_normalization",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("raw_action", sa.Text(), nullable=False),
        sa.Column("normalized_stage", sa.String(50), nullable=False, server_default="unknown"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default=sa.text("1.0")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "executive_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jurisdiction_id", sa.Integer(), sa.ForeignKey("jurisdictions.id"), nullable=False),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("order_number", sa.String(50), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("signing_date", sa.DateTime(), nullable=True),
        sa.Column("federal_register_number", sa.String(100), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="signed"),
        sa.Column("full_text_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_executive_orders_jurisdiction_id", "executive_orders", ["jurisdiction_id"])
    op.create_index("ix_executive_orders_signing_date", "executive_orders", ["signing_date"])

    op.create_table(
        "regulatory_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jurisdiction_id", sa.Integer(), sa.ForeignKey("jurisdictions.id"), nullable=False),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("agency", sa.String(200), nullable=True),
        sa.Column("docket_id", sa.String(200), nullable=True),
        sa.Column("action_type", sa.String(100), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("comment_start_date", sa.DateTime(), nullable=True),
        sa.Column("comment_end_date", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="proposed"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "guidance_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jurisdiction_id", sa.Integer(), sa.ForeignKey("jurisdictions.id"), nullable=False),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("agency", sa.String(200), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("category", sa.String(200), nullable=True),
        sa.Column("effective_date", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="active"),
        sa.Column("source_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "judicial_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jurisdiction_id", sa.Integer(), sa.ForeignKey("jurisdictions.id"), nullable=False),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("court", sa.String(200), nullable=False),
        sa.Column("case_number", sa.String(200), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("decision_date", sa.DateTime(), nullable=True),
        sa.Column("opinion_type", sa.String(100), nullable=True),
        sa.Column("opinion_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "press_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jurisdiction_id", sa.Integer(), sa.ForeignKey("jurisdictions.id"), nullable=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("event_type", sa.String(100), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("url", sa.String(500), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "interviews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("jurisdiction_id", sa.Integer(), sa.ForeignKey("jurisdictions.id"), nullable=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("official_id", sa.Integer(), sa.ForeignKey("officials.id"), nullable=True),
        sa.Column("source", sa.String(200), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("interview_date", sa.DateTime(), nullable=True),
        sa.Column("transcript_url", sa.String(500), nullable=True),
        sa.Column("video_url", sa.String(500), nullable=True),
        sa.Column("topics", sa.Text(), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "military_directives",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("directive_number", sa.String(100), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("directive_type", sa.String(50), nullable=False, server_default="other"),
        sa.Column("effective_date", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="active"),
        sa.Column("supersedes", sa.String(200), nullable=True),
        sa.Column("source_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_military_directives_org_id", "military_directives", ["organization_id"])
    op.create_index("ix_military_directives_type", "military_directives", ["directive_type"])
    op.create_index("ix_military_directives_effective_date", "military_directives", ["effective_date"])

    op.create_table(
        "personnel_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("official_id", sa.Integer(), sa.ForeignKey("officials.id"), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("action_type", sa.String(50), nullable=False, server_default="appointment"),
        sa.Column("person_name", sa.String(200), nullable=False),
        sa.Column("person_rank", sa.String(100), nullable=True),
        sa.Column("title", sa.String(300), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("action_date", sa.DateTime(), nullable=True),
        sa.Column("source_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_personnel_actions_org_id", "personnel_actions", ["organization_id"])
    op.create_index("ix_personnel_actions_type", "personnel_actions", ["action_type"])
    op.create_index("ix_personnel_actions_date", "personnel_actions", ["action_date"])

    op.create_table(
        "congressional_testimony",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("official_id", sa.Integer(), sa.ForeignKey("officials.id"), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=True, unique=True),
        sa.Column("committee", sa.String(300), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("testimony_date", sa.DateTime(), nullable=True),
        sa.Column("transcript_url", sa.String(500), nullable=True),
        sa.Column("video_url", sa.String(500), nullable=True),
        sa.Column("source_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_congressional_testimony_org_id", "congressional_testimony", ["organization_id"])
    op.create_index("ix_congressional_testimony_date", "congressional_testimony", ["testimony_date"])
    op.create_index("ix_congressional_testimony_committee", "congressional_testimony", ["committee"])

    op.create_table(
        "contract_awards",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("contract_number", sa.String(200), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("vendor", sa.String(300), nullable=True),
        sa.Column("amount_cents", sa.BigInteger(), nullable=True),
        sa.Column("award_date", sa.DateTime(), nullable=True),
        sa.Column("piid", sa.String(200), nullable=True),
        sa.Column("source_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_contract_awards_org_id", "contract_awards", ["organization_id"])
    op.create_index("ix_contract_awards_date", "contract_awards", ["award_date"])
    op.create_index("ix_contract_awards_vendor", "contract_awards", ["vendor"])

    op.create_table(
        "foia_releases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("source_id", sa.String(200), nullable=False, unique=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("release_date", sa.DateTime(), nullable=True),
        sa.Column("document_count", sa.Integer(), nullable=True),
        sa.Column("collection_name", sa.String(300), nullable=True),
        sa.Column("source_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_foia_releases_org_id", "foia_releases", ["organization_id"])
    op.create_index("ix_foia_releases_date", "foia_releases", ["release_date"])

    op.create_table(
        "cross_references",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("source_entity_id", sa.Integer(), nullable=False),
        sa.Column("target_type", sa.String(50), nullable=False),
        sa.Column("target_entity_id", sa.Integer(), nullable=False),
        sa.Column("relationship_type", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "source_type", "source_entity_id", "target_type", "target_entity_id",
            name="uq_cross_references_source_target",
        ),
    )

    op.create_table(
        "data_source_status",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_name", sa.String(100), nullable=False, unique=True),
        sa.Column("last_poll_at", sa.DateTime(), nullable=True),
        sa.Column("last_success_at", sa.DateTime(), nullable=True),
        sa.Column("records_fetched", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(50), nullable=False, server_default="idle"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("data_source_status")
    op.drop_table("cross_references")
    op.drop_table("foia_releases")
    op.drop_table("contract_awards")
    op.drop_table("congressional_testimony")
    op.drop_table("personnel_actions")
    op.drop_table("military_directives")
    op.drop_table("interviews")
    op.drop_table("press_events")
    op.drop_table("judicial_decisions")
    op.drop_table("guidance_documents")
    op.drop_table("regulatory_actions")
    op.drop_table("executive_orders")
    op.drop_table("bill_action_normalization")
    op.drop_table("bill_sponsors")
    op.drop_table("bill_actions")
    op.drop_table("bills")
    op.drop_table("officials")
    op.drop_table("organization_feeds")
    op.drop_table("organizations")
    op.drop_table("jurisdictions")
