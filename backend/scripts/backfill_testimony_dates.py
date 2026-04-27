"""90-day backfill: re-extract hearing date from stored testimony text.

Targets ``congressional_testimony`` rows created in the last 90 days where
``testimony_date`` is NULL or appears to equal a fallback (within 24 h of
``created_at``). Tries the title first, then the summary.

The text parser is the shared ``parse_us_human_date`` helper, identical to
what the live worker now uses for new ingests.

Usage (inside backend container):
    python -m scripts.backfill_testimony_dates
"""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import or_, select

from app.database import async_session
from app.dateutils import parse_us_human_date
from app.models.congressional_testimony import CongressionalTestimony

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
from app.config import install_log_redaction  # noqa: E402

install_log_redaction()
logger = logging.getLogger("backfill_testimony_dates")

WINDOW_DAYS = 90
FALLBACK_TOLERANCE = timedelta(hours=24)


def _looks_like_fallback(testimony_dt: datetime | None, created_at: datetime) -> bool:
    """True when testimony_date is suspiciously close to scrape time."""
    if testimony_dt is None:
        return True
    return abs(testimony_dt - created_at) <= FALLBACK_TOLERANCE


async def main() -> None:
    cutoff = datetime.utcnow() - timedelta(days=WINDOW_DAYS)
    seen = updated = 0

    async with async_session() as session:
        rows = (
            await session.execute(
                select(CongressionalTestimony).where(
                    CongressionalTestimony.created_at >= cutoff,
                    or_(
                        CongressionalTestimony.testimony_date.is_(None),
                        # Also revisit rows whose date may be a scrape-time fallback.
                        CongressionalTestimony.testimony_date.isnot(None),
                    ),
                ),
            )
        ).scalars().all()
        seen = len(rows)
        for row in rows:
            if not _looks_like_fallback(row.testimony_date, row.created_at):
                continue
            extracted = parse_us_human_date(row.title)
            if extracted is None:
                extracted = parse_us_human_date(row.summary)
            if extracted is None or extracted == row.testimony_date:
                continue
            logger.info(
                "Testimony id=%d testimony_date %r -> %r (title=%r)",
                row.id, row.testimony_date, extracted, (row.title or "")[:80],
            )
            row.testimony_date = extracted
            updated += 1

        await session.commit()

    logger.info("testimony backfill done: seen=%d updated=%d", seen, updated)


if __name__ == "__main__":
    asyncio.run(main())
