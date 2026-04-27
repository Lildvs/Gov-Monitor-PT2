"""Data retention policy -- archive old records beyond 2 prior sessions."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_, select

from app.database import async_session
from app.models.bill import Bill
from app.models.interview import Interview
from app.models.press_event import PressEvent

logger = logging.getLogger(__name__)

ARCHIVE_DAYS = 365 * 3
# Bills sit in "Vetoed/Dead" for 6 months after the dead-bill sweeper marks
# them so users have a window to spot regressions, then they're deleted.
# The clock runs from ``status_changed_at`` (NOT ``last_action_date``) so a
# clerical follow-up on a long-dead bill doesn't reset the timer.
BILL_DEAD_RETENTION_DAYS = 30 * 6
TERMINAL_DEAD_STATUSES: tuple[str, ...] = ("failed", "vetoed")


async def run_data_retention() -> dict[str, int]:
    """Delete records older than ARCHIVE_DAYS from high-volume tables."""
    cutoff = datetime.utcnow() - timedelta(days=ARCHIVE_DAYS)
    bill_cutoff = datetime.utcnow() - timedelta(days=BILL_DEAD_RETENTION_DAYS)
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
                logger.info(
                    "Archived %d rows from %s (older than %s)",
                    count, table_name, cutoff.date(),
                )

        # Bills branch: drop terminal-dead rows whose archive window has
        # elapsed. Cascade on bill_actions/bill_sponsors handles the children.
        bill_count = (await session.execute(
            select(func.count())
            .select_from(Bill)
            .where(
                Bill.status.in_(TERMINAL_DEAD_STATUSES),
                or_(
                    Bill.status_changed_at < bill_cutoff,
                    # Belt-and-suspenders for legacy rows whose
                    # ``status_changed_at`` was never populated by a worker
                    # — fall back to ``last_action_date``.
                    (Bill.status_changed_at.is_(None))
                    & (Bill.last_action_date < bill_cutoff),
                ),
            ),
        )).scalar_one()

        if bill_count > 0:
            await session.execute(
                delete(Bill).where(
                    Bill.status.in_(TERMINAL_DEAD_STATUSES),
                    or_(
                        Bill.status_changed_at < bill_cutoff,
                        (Bill.status_changed_at.is_(None))
                        & (Bill.last_action_date < bill_cutoff),
                    ),
                ),
            )
            deleted["bills"] = bill_count
            logger.info(
                "Archived %d bills (status in %s, older than %s)",
                bill_count, TERMINAL_DEAD_STATUSES, bill_cutoff.date(),
            )

        if deleted:
            await session.commit()

    return deleted
