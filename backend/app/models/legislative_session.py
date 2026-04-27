from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.jurisdiction import Jurisdiction


class LegislativeSession(Base):
    """Per-jurisdiction legislative session metadata.

    Populated by the LegiScan worker (``getSessionList``) and consulted by
    ``dead_bill_sweeper`` to mark bills failed once their session adjourns
    ``sine die``. ``source`` distinguishes provider so future Congress.gov
    or OpenStates pollers can write here without colliding.
    """

    __tablename__ = "legislative_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    jurisdiction_id: Mapped[int] = mapped_column(
        ForeignKey("jurisdictions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Provider-native session identifier (e.g. LegiScan ``session_id``,
    # Congress.gov ``congress`` number).
    session_id: Mapped[str] = mapped_column(String(100), nullable=False)
    session_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    year_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    year_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sine_die: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    prior: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    special: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    session_tag: Mapped[str | None] = mapped_column(String(100), nullable=True)
    session_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # When LegiScan flips ``sine_die`` to 1; we record the observation moment
    # (provider does not always supply an exact adjournment timestamp).
    adjourned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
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
        UniqueConstraint(
            "jurisdiction_id",
            "session_id",
            "source",
            name="uq_legislative_sessions_juris_session_source",
        ),
        Index("ix_legislative_sessions_jurisdiction_id", "jurisdiction_id"),
        Index("ix_legislative_sessions_sine_die", "sine_die"),
    )

    jurisdiction: Mapped[Jurisdiction] = relationship("Jurisdiction")
