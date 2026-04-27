"""90-day backfill: prefer ``date_decided`` over ``date_filed`` for CL clusters.

For ``judicial_decisions`` rows whose ``source_id`` starts with
``courtlistener:`` (and is NOT a docket / opinion / audio / person /
disclosure variant), re-fetch the cluster from CourtListener and update
``decision_date`` to the authoritative ``date_decided`` when present.

A token is optional but recommended (raises rate cap from 100/min to
4000/min). Reads ``settings.courtlistener_token``.

Usage (inside backend container):
    python -m scripts.backfill_courtlistener_dates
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
from app.models.judicial_decision import JudicialDecision

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
from app.config import install_log_redaction  # noqa: E402

install_log_redaction()
logger = logging.getLogger("backfill_courtlistener")

WINDOW_DAYS = 90
CL_CLUSTER_URL = "https://www.courtlistener.com/api/rest/v4/clusters/{cid}/"
INTER_REQUEST_DELAY = 0.25


def _cluster_id(source_id: str) -> str | None:
    if not source_id.startswith("courtlistener:"):
        return None
    rest = source_id.split(":", 1)[1]
    if ":" in rest:
        return None
    return rest or None


async def main() -> None:
    cutoff = datetime.utcnow() - timedelta(days=WINDOW_DAYS)
    seen = updated = 0

    headers: dict[str, str] = {}
    token = settings.courtlistener_token
    if token:
        headers["Authorization"] = f"Token {token}"
    else:
        logger.warning(
            "CourtListener token missing; falling back to anonymous rate limit",
        )

    async with async_session() as session, httpx.AsyncClient(headers=headers) as client:
        rows = (
            await session.execute(
                select(JudicialDecision).where(
                    JudicialDecision.source_id.like("courtlistener:%"),
                    JudicialDecision.created_at >= cutoff,
                ),
            )
        ).scalars().all()
        seen = len(rows)
        for row in rows:
            cid = _cluster_id(row.source_id)
            if not cid:
                continue
            try:
                r = await client.get(CL_CLUSTER_URL.format(cid=cid), timeout=60.0)
            except httpx.HTTPError as exc:
                logger.warning("CL fetch cluster=%s failed: %s", cid, exc)
                await asyncio.sleep(INTER_REQUEST_DELAY)
                continue
            await asyncio.sleep(INTER_REQUEST_DELAY)
            if r.status_code == 404:
                continue
            if r.status_code != 200:
                logger.warning("CL cluster=%s HTTP %s", cid, r.status_code)
                continue
            try:
                payload = r.json()
            except ValueError:
                continue
            authoritative = parse_iso_event_date(
                payload.get("date_decided"),
            ) or parse_iso_event_date(payload.get("date_filed"))
            if authoritative and authoritative != row.decision_date:
                logger.info(
                    "Judicial id=%d cluster=%s decision_date %r -> %r",
                    row.id, cid, row.decision_date, authoritative,
                )
                row.decision_date = authoritative
                updated += 1

        await session.commit()

    logger.info("CourtListener backfill done: seen=%d updated=%d", seen, updated)


if __name__ == "__main__":
    asyncio.run(main())
