"""90-day backfill: populate ``contract_awards.posted_date`` from SAM.gov.

Uses a single paginated sweep of the SAM opportunities search endpoint
(``postedFrom`` / ``postedTo``) and joins by ``noticeId`` against existing
``contract_awards`` rows.  Drastically cheaper than one HTTP call per
row.

Updates:
  * ``contract_awards.posted_date``  ← ``opp.postedDate``
  * ``contract_awards.award_date``   ← ``opp.award.awardDate`` (when present)

Reads ``settings.sam_gov_api_key``. Skips gracefully when missing.

Usage (inside backend container):
    python -m scripts.backfill_sam_posted_date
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
from app.dateutils import parse_html_event_date
from app.models.contract_award import ContractAward

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
from app.config import install_log_redaction  # noqa: E402

install_log_redaction()
logger = logging.getLogger("backfill_sam")

WINDOW_DAYS = 90
SAM_SEARCH_URL = "https://api.sam.gov/opportunities/v2/search"
PAGE_LIMIT = 100
INTER_PAGE_DELAY = 2.0
SAM_DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
    "%m/%d/%Y",
)


def _fmt_date(d: datetime) -> str:
    return d.strftime("%m/%d/%Y")


async def _fetch_page(
    client: httpx.AsyncClient, api_key: str, posted_from: str, posted_to: str, offset: int,
) -> dict | None:
    params = {
        "api_key": api_key,
        "postedFrom": posted_from,
        "postedTo": posted_to,
        "limit": str(PAGE_LIMIT),
        "offset": str(offset),
    }
    try:
        r = await client.get(SAM_SEARCH_URL, params=params, timeout=120.0)
    except httpx.HTTPError as exc:
        logger.warning("SAM page offset=%d failed: %s", offset, exc)
        return None
    if r.status_code == 429:
        logger.warning("SAM 429; backing off 60s")
        await asyncio.sleep(60)
        return None
    if r.status_code != 200:
        logger.warning("SAM HTTP %s body=%r", r.status_code, r.text[:200])
        return None
    try:
        return r.json()
    except ValueError:
        return None


async def main() -> None:
    api_key = settings.sam_gov_api_key
    if not api_key:
        logger.warning("SAM.gov API key missing; nothing to do")
        return

    cutoff = datetime.utcnow() - timedelta(days=WINDOW_DAYS)
    posted_from = _fmt_date(cutoff)
    posted_to = _fmt_date(datetime.utcnow())

    by_notice: dict[str, dict] = {}
    offset = 0
    fetched = 0
    consecutive_failures = 0
    MAX_CONSECUTIVE_FAILURES = 3  # bail out instead of spinning on rate-limit
    async with httpx.AsyncClient() as client:
        while True:
            payload = await _fetch_page(client, api_key, posted_from, posted_to, offset)
            if payload is None:
                consecutive_failures += 1
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    logger.warning(
                        "SAM aborting after %d consecutive failures (likely "
                        "daily quota exhausted); proceeding to update DB with "
                        "what we have", consecutive_failures,
                    )
                    break
                continue
            consecutive_failures = 0
            opps = payload.get("opportunitiesData") or []
            if not opps:
                break
            for opp in opps:
                if not isinstance(opp, dict):
                    continue
                nid = opp.get("noticeId")
                if not nid:
                    continue
                by_notice[nid] = opp
            fetched += len(opps)
            total = payload.get("totalRecords") or 0
            logger.info(
                "SAM page offset=%d returned=%d cumulative=%d total=%s",
                offset, len(opps), fetched, total,
            )
            offset += PAGE_LIMIT
            if total and offset >= int(total):
                break
            await asyncio.sleep(INTER_PAGE_DELAY)

    logger.info("SAM API sweep done: %d unique notices fetched", len(by_notice))
    if not by_notice:
        return

    seen = updated = 0
    async with async_session() as session:
        rows = (
            await session.execute(
                select(ContractAward).where(
                    ContractAward.source_id.like("sam_gov:%"),
                    ContractAward.created_at >= cutoff,
                ),
            )
        ).scalars().all()
        seen = len(rows)
        for row in rows:
            notice = row.source_id.split(":", 1)[1] if ":" in row.source_id else None
            if not notice:
                continue
            opp = by_notice.get(notice)
            if not opp:
                continue
            posted_dt = parse_html_event_date(opp.get("postedDate"), SAM_DATE_FORMATS)
            award_data = opp.get("award") or {}
            award_dt = parse_html_event_date(
                award_data.get("awardDate") if isinstance(award_data, dict) else None,
                SAM_DATE_FORMATS,
            )
            changed = False
            if posted_dt and posted_dt != row.posted_date:
                row.posted_date = posted_dt
                changed = True
            if award_dt and award_dt != row.award_date:
                row.award_date = award_dt
                changed = True
            if changed:
                logger.info(
                    "Contract id=%d notice=%s posted=%s award=%s",
                    row.id, notice, posted_dt, award_dt,
                )
                updated += 1

        await session.commit()

    logger.info(
        "SAM backfill done: api_notices=%d db_seen=%d updated=%d",
        len(by_notice), seen, updated,
    )


if __name__ == "__main__":
    asyncio.run(main())
