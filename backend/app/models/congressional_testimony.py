from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.official import Official
    from app.models.organization import Organization


class CongressionalTestimony(Base):
    __tablename__ = "congressional_testimony"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id"),
        nullable=True,
    )
    official_id: Mapped[int | None] = mapped_column(
        ForeignKey("officials.id"),
        nullable=True,
    )
    source_id: Mapped[str | None] = mapped_column(
        String(200), nullable=True, unique=True,
    )
    committee: Mapped[str] = mapped_column(String(300), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    testimony_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    transcript_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    video_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    __table_args__ = (
        Index("ix_congressional_testimony_org_id", "organization_id"),
        Index("ix_congressional_testimony_date", "testimony_date"),
        Index("ix_congressional_testimony_committee", "committee"),
    )

    organization: Mapped[Organization | None] = relationship(
        "Organization",
    )
    official: Mapped[Official | None] = relationship("Official")
