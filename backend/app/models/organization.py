from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.contract_award import ContractAward
    from app.models.executive_order import ExecutiveOrder
    from app.models.foia_release import FoiaRelease
    from app.models.guidance_document import GuidanceDocument
    from app.models.interview import Interview
    from app.models.military_directive import MilitaryDirective
    from app.models.official import Official
    from app.models.personnel_action import PersonnelAction
    from app.models.press_event import PressEvent
    from app.models.regulatory_action import RegulatoryAction


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id"),
        nullable=True,
    )
    federal_register_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    govman_entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    abbreviation: Mapped[str | None] = mapped_column(String(200), nullable=True)
    org_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="independent_agency",
        server_default=text("'independent_agency'"),
    )
    branch: Mapped[str | None] = mapped_column(String(20), nullable=True)
    website_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    budget_authority_cents: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True,
    )
    total_obligations_cents: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    __table_args__ = (
        Index("ix_organizations_parent_id", "parent_id"),
        Index("ix_organizations_abbreviation", "abbreviation"),
        Index("ix_organizations_org_type", "org_type"),
    )

    parent: Mapped[Organization | None] = relationship(
        "Organization",
        remote_side="Organization.id",
        back_populates="children",
    )
    children: Mapped[list[Organization]] = relationship(
        "Organization",
        back_populates="parent",
    )
    feeds: Mapped[list[OrganizationFeed]] = relationship(
        "OrganizationFeed",
        back_populates="organization",
        cascade="all, delete-orphan",
    )
    officials = relationship("Official", back_populates="organization")
    executive_orders = relationship("ExecutiveOrder", back_populates="organization")
    regulatory_actions = relationship("RegulatoryAction", back_populates="organization")
    guidance_documents = relationship("GuidanceDocument", back_populates="organization")
    press_events = relationship("PressEvent", back_populates="organization")
    interviews = relationship("Interview", back_populates="organization")
    military_directives = relationship(
        "MilitaryDirective", back_populates="organization",
    )
    personnel_actions = relationship("PersonnelAction", back_populates="organization")
    contract_awards = relationship("ContractAward", back_populates="organization")
    foia_releases = relationship("FoiaRelease", back_populates="organization")


class OrganizationFeed(Base):
    __tablename__ = "organization_feeds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    feed_url: Mapped[str] = mapped_column(String(500), nullable=False)
    feed_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="rss",
        server_default=text("'rss'"),
    )
    content_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="press",
        server_default=text("'press'"),
    )
    poll_interval_minutes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=30,
        server_default=text("30"),
    )
    # Per-feed parser knobs: selectors, pagination cursors, rate-limit
    # overrides, content-shape hints. Schema is intentionally free-form
    # because each new federal source (CISA, FDA, IRS, OSHA, OCC, CMS, DOJ)
    # has different scrape requirements.
    parser_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False,
    )

    __table_args__ = (
        Index("ix_organization_feeds_org_id", "organization_id"),
        Index("ix_organization_feeds_content_type", "content_type"),
    )

    organization: Mapped[Organization] = relationship(
        "Organization", back_populates="feeds",
    )
