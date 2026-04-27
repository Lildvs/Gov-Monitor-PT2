from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.jurisdiction import Jurisdiction
    from app.models.organization import Organization


class ExecutiveOrder(Base):
    __tablename__ = "executive_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    jurisdiction_id: Mapped[int] = mapped_column(
        ForeignKey("jurisdictions.id"),
        nullable=False,
    )
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id"),
        nullable=True,
    )
    source_id: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    order_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    signing_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    publication_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    federal_register_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="signed",
        server_default=text("'signed'"),
    )
    full_text_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    governor_label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_executive_orders_jurisdiction_id", "jurisdiction_id"),
        Index("ix_executive_orders_signing_date", "signing_date"),
    )

    jurisdiction: Mapped[Jurisdiction] = relationship(
        "Jurisdiction",
        back_populates="executive_orders",
    )
    organization: Mapped[Organization | None] = relationship(
        "Organization",
        back_populates="executive_orders",
    )
