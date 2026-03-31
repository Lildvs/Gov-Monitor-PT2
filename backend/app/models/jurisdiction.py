from __future__ import annotations

from datetime import datetime
from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Jurisdiction(Base):
    __tablename__ = "jurisdictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    abbreviation: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    fips_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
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

    officials = relationship("Official", back_populates="jurisdiction")
    bills = relationship("Bill", back_populates="jurisdiction")
    executive_orders = relationship("ExecutiveOrder", back_populates="jurisdiction")
    regulatory_actions = relationship("RegulatoryAction", back_populates="jurisdiction")
    guidance_documents = relationship("GuidanceDocument", back_populates="jurisdiction")
    judicial_decisions = relationship("JudicialDecision", back_populates="jurisdiction")
    press_events = relationship("PressEvent", back_populates="jurisdiction")
    interviews = relationship("Interview", back_populates="jurisdiction")
