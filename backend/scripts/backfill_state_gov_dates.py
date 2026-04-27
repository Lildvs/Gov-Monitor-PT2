"""90-day backfill: re-extract action dates from stored text for state_gov rows.

Touches rows whose ``source_id`` was minted by ``state_gov_worker``
(``state_gov:eo:*``, ``state_gov:jud:*``, ``state_gov:guid:*``) within the
last 90 days. Idempotent and safe to re-run.

The fix is purely in-database: it parses ``title`` and ``summary`` with the
verb-anchored regexes from ``state_gov_worker`` to lift signing /
decision / effective dates that the legacy code missed and stored as
``created_at``-derived fallbacks.

Usage (inside backend container):
    python -m scripts.backfill_state_gov_dates
"""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.database import async_session
from app.models.executive_order import ExecutiveOrder
from app.models.guidance_document import GuidanceDocument
from app.models.judicial_decision import JudicialDecision
from app.workers.state_gov_worker import (
    _EO_ACTION_RE,
    _GUIDANCE_ACTION_RE,
    _JUDICIAL_ACTION_RE,
    _extract_action_date,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
from app.config import install_log_redaction  # noqa: E402

install_log_redaction()
logger = logging.getLogger("backfill_state_gov_dates")

WINDOW_DAYS = 90


async def main() -> None:
    cutoff = datetime.utcnow() - timedelta(days=WINDOW_DAYS)
    eo_updated = jud_updated = guid_updated = 0
    eo_seen = jud_seen = guid_seen = 0

    async with async_session() as session:
        eo_rows = (
            await session.execute(
                select(ExecutiveOrder).where(
                    ExecutiveOrder.source_id.like("state_gov:eo:%"),
                    ExecutiveOrder.created_at >= cutoff,
                ),
            )
        ).scalars().all()
        eo_seen = len(eo_rows)
        for row in eo_rows:
            extracted = _extract_action_date(row.title, row.summary, _EO_ACTION_RE)
            if extracted and extracted != row.signing_date:
                logger.info(
                    "EO id=%d signing_date %r -> %r (title=%r)",
                    row.id, row.signing_date, extracted, (row.title or "")[:80],
                )
                row.signing_date = extracted
                eo_updated += 1

        jud_rows = (
            await session.execute(
                select(JudicialDecision).where(
                    JudicialDecision.source_id.like("state_gov:jud:%"),
                    JudicialDecision.created_at >= cutoff,
                ),
            )
        ).scalars().all()
        jud_seen = len(jud_rows)
        for row in jud_rows:
            extracted = _extract_action_date(row.title, row.summary, _JUDICIAL_ACTION_RE)
            if extracted and extracted != row.decision_date:
                logger.info(
                    "Judicial id=%d decision_date %r -> %r (title=%r)",
                    row.id, row.decision_date, extracted, (row.title or "")[:80],
                )
                row.decision_date = extracted
                jud_updated += 1

        guid_rows = (
            await session.execute(
                select(GuidanceDocument).where(
                    GuidanceDocument.source_id.like("state_gov:guid:%"),
                    GuidanceDocument.created_at >= cutoff,
                ),
            )
        ).scalars().all()
        guid_seen = len(guid_rows)
        for row in guid_rows:
            extracted = _extract_action_date(row.title, row.summary, _GUIDANCE_ACTION_RE)
            if extracted and extracted != row.effective_date:
                logger.info(
                    "Guidance id=%d effective_date %r -> %r (title=%r)",
                    row.id, row.effective_date, extracted, (row.title or "")[:80],
                )
                row.effective_date = extracted
                guid_updated += 1

        await session.commit()

    logger.info(
        "state_gov backfill done: EO seen=%d updated=%d | "
        "Judicial seen=%d updated=%d | Guidance seen=%d updated=%d",
        eo_seen, eo_updated, jud_seen, jud_updated, guid_seen, guid_updated,
    )


if __name__ == "__main__":
    asyncio.run(main())
