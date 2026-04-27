from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.jurisdiction import Jurisdiction
    from app.models.official import Official


class Bill(Base):
    __tablename__ = "bills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    jurisdiction_id: Mapped[int] = mapped_column(
        ForeignKey("jurisdictions.id"),
        nullable=False,
    )
    source_id: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    bill_number: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="introduced",
        server_default=text("'introduced'"),
    )
    introduced_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_action_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Updated by workers (and the bill_status service) only when ``status``
    # actually moves; the 6-month retention/archive clock counts from here.
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    chamber: Mapped[str | None] = mapped_column(String(50), nullable=True)
    session: Mapped[str | None] = mapped_column(String(100), nullable=True)
    subjects: Mapped[str | None] = mapped_column(Text, nullable=True)
    full_text_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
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

    # FTS GIN index is created in Alembic (PostgreSQL-only); omit here so SQLite tests can create_all.
    __table_args__ = (
        Index("ix_bills_jurisdiction_id", "jurisdiction_id"),
        Index("ix_bills_status", "status"),
        Index("ix_bills_status_changed_at", "status_changed_at"),
    )

    jurisdiction: Mapped[Jurisdiction] = relationship("Jurisdiction", back_populates="bills")
    actions: Mapped[list[BillAction]] = relationship(
        "BillAction",
        back_populates="bill",
        cascade="all, delete-orphan",
    )
    sponsors: Mapped[list[BillSponsor]] = relationship(
        "BillSponsor",
        back_populates="bill",
        cascade="all, delete-orphan",
    )


class BillAction(Base):
    __tablename__ = "bill_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bill_id: Mapped[int] = mapped_column(
        ForeignKey("bills.id", ondelete="CASCADE"),
        nullable=False,
    )
    action_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    action_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    chamber: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )

    bill: Mapped[Bill] = relationship("Bill", back_populates="actions")


class BillSponsor(Base):
    __tablename__ = "bill_sponsors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bill_id: Mapped[int] = mapped_column(
        ForeignKey("bills.id", ondelete="CASCADE"),
        nullable=False,
    )
    official_id: Mapped[int | None] = mapped_column(
        ForeignKey("officials.id"),
        nullable=True,
    )
    sponsor_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )

    bill: Mapped[Bill] = relationship("Bill", back_populates="sponsors")
    official: Mapped[Official | None] = relationship("Official", back_populates="bill_sponsors")
