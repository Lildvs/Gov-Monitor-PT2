from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.official import Official
    from app.models.organization import Organization


class PersonnelAction(Base):
    __tablename__ = "personnel_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"),
        nullable=False,
    )
    official_id: Mapped[int | None] = mapped_column(
        ForeignKey("officials.id"),
        nullable=True,
    )
    source_id: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    action_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="appointment",
        server_default=text("'appointment'"),
    )
    person_name: Mapped[str] = mapped_column(String(200), nullable=False)
    person_rank: Mapped[str | None] = mapped_column(String(100), nullable=True)
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    action_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    __table_args__ = (
        Index("ix_personnel_actions_org_id", "organization_id"),
        Index("ix_personnel_actions_type", "action_type"),
        Index("ix_personnel_actions_date", "action_date"),
    )

    organization: Mapped[Organization] = relationship(
        "Organization", back_populates="personnel_actions",
    )
    official: Mapped[Official | None] = relationship("Official")
