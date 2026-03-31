"""Data retention policy -- archive old records beyond 2 prior sessions."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.press_event import PressEvent
from app.models.interview import Interview

logger = logging.getLogger(__name__)

ARCHIVE_DAYS = 365 * 3


async def run_data_retention() -> dict[str, int]:
    """Delete records older than ARCHIVE_DAYS from high-volume tables."""
    cutoff = datetime.utcnow() - timedelta(days=ARCHIVE_DAYS)
    deleted: dict[str, int] = {}

    tables_with_created_at = [
        ("press_events", PressEvent),
        ("interviews", Interview),
    ]

    async with async_session() as session:
        for table_name, model in tables_with_created_at:
            count_result = await session.execute(
                select(func.count()).select_from(model).where(
                    model.created_at < cutoff
                )
            )
            count = count_result.scalar_one()

            if count > 0:
                await session.execute(
                    delete(model).where(model.created_at < cutoff)
                )
                deleted[table_name] = count
                logger.info("Archived %d rows from %s (older than %s)", count, table_name, cutoff.date())

        if deleted:
            await session.commit()

    return deleted
