"""90-day backfill: re-derive bill dates from OpenStates ``actions[]``.

For ``bills`` rows whose ``source_id`` starts with ``openstates:`` and
whose ``created_at`` is within 90 days, re-fetch the bill (with
``include=actions``) and recompute:

  * introduced_date   -- earliest action with classification 'introduction'
  * last_action_date  -- latest action

Both columns are updated only when the freshly derived value disagrees
with what is stored.

Reads ``settings.openstates_api_key``.  Skips gracefully when missing.

Usage (inside backend container):
    python -m scripts.backfill_openstates_dates
"""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.dateutils import parse_iso_event_date
from app.models.bill import Bill

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
from app.config import install_log_redaction  # noqa: E402

install_log_redaction()
logger = logging.getLogger("backfill_openstates")

WINDOW_DAYS = 90
OS_BILL_URL = "https://v3.openstates.org/bills/{ocd}"
INTER_REQUEST_DELAY = 1.2  # OpenStates: 30 req/min on free tier; ~50 req/min with margin
COMMIT_EVERY = 50
MAX_CONSECUTIVE_RATE_LIMITS = 5  # bail out if daily quota exhausted


def _openstates_id(source_id: str) -> str | None:
    if not source_id.startswith("openstates:"):
        return None
    return source_id.split(":", 1)[1] or None


def _extract_action_dates(
    actions: list[dict] | None,
) -> tuple[datetime | None, datetime | None]:
    if not actions:
        return None, None
    first = last = None
    for a in actions:
        d = parse_iso_event_date(a.get("date"))
        if d is None:
            continue
        if last is None or d > last:
            last = d
        classes = a.get("classification") or []
        if "introduction" in classes and (first is None or d < first):
            first = d
    return first, last


async def main() -> None:
    api_key = settings.openstates_api_key
    if not api_key:
        logger.warning("OpenStates API key missing; nothing to do")
        return

    cutoff = datetime.utcnow() - timedelta(days=WINDOW_DAYS)
    seen = updated = 0
    headers = {"X-API-KEY": api_key}

    async with async_session() as session, httpx.AsyncClient(headers=headers) as client:
        rows = (
            await session.execute(
                select(Bill).where(
                    Bill.source_id.like("openstates:%"),
                    Bill.created_at >= cutoff,
                ),
            )
        ).scalars().all()
        seen = len(rows)
        consecutive_429 = 0
        for idx, row in enumerate(rows, start=1):
            if idx % COMMIT_EVERY == 0:
                await session.commit()
                logger.info("checkpoint commit at row %d/%d (updated=%d)", idx, seen, updated)
            if consecutive_429 >= MAX_CONSECUTIVE_RATE_LIMITS:
                logger.warning(
                    "OpenStates aborting after %d consecutive 429s "
                    "(likely daily quota exhausted); committing partial results",
                    consecutive_429,
                )
                break
            ocd = _openstates_id(row.source_id)
            if not ocd:
                continue
            try:
                r = await client.get(
                    OS_BILL_URL.format(ocd=ocd),
                    params={"include": "actions"},
                    timeout=60.0,
                )
            except httpx.HTTPError as exc:
                logger.warning("OpenStates fetch %s failed: %s", ocd, exc)
                await asyncio.sleep(INTER_REQUEST_DELAY)
                continue
            await asyncio.sleep(INTER_REQUEST_DELAY)
            if r.status_code == 429:
                consecutive_429 += 1
                logger.warning(
                    "OpenStates 429 (#%d consecutive); backing off 30s",
                    consecutive_429,
                )
                await asyncio.sleep(30)
                continue
            if r.status_code != 200:
                continue
            consecutive_429 = 0
            try:
                payload = r.json()
            except ValueError:
                continue
            first, last = _extract_action_dates(payload.get("actions"))
            changed = False
            if first and first != row.introduced_date:
                row.introduced_date = first
                changed = True
            if last and last != row.last_action_date:
                row.last_action_date = last
                changed = True
            if changed:
                logger.info(
                    "Bill id=%d ocd=%s introduced=%s last_action=%s",
                    row.id, ocd, first, last,
                )
                updated += 1

        await session.commit()

    logger.info("OpenStates backfill done: seen=%d updated=%d", seen, updated)


if __name__ == "__main__":
    asyncio.run(main())
