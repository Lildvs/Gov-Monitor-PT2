"""One-shot migration: move USCG Maritime Commons items from
``press_events`` to ``guidance_documents``.

These items were originally inserted by the legacy USCG news scraper as
PressEvents because the parser could not extract their dates and routed
everything from news.uscg.mil to a single table. With the parser fix
(see ``_parse_uscg_news_html`` + sibling-date extraction), new items are
correctly routed to ``guidance_documents``. This script migrates the
existing rows so the Press tab no longer surfaces maritime advisories.

Idempotent:
  * Looks up rows in ``press_events`` whose URL matches
    ``%/maritime-commons/Article/%``.
  * For each row, INSERT into ``guidance_documents`` (skipping if a row
    with the same ``source_url`` already exists), then DELETE the
    ``press_events`` row.
  * Wraps everything in a single transaction; rolls back on any error.
  * Re-fetches the live USCG home page once to recover ``effective_date``
    when the existing row has no ``published_at`` value.

Usage (inside backend container):
    python -m scripts.migrate_uscg_maritime_commons [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from sqlalchemy import delete, select

from app.database import async_session
from app.models.guidance_document import GuidanceDocument
from app.models.jurisdiction import Jurisdiction
from app.models.organization import Organization
from app.models.press_event import PressEvent
from app.workers.akamai_navigate_headers import AKAMAI_NAVIGATE_HEADERS
from app.workers.military_press_worker import (
    USCG_NEWS_HOME,
    _classify_maritime_commons,
    _parse_uscg_news_html,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("migrate_uscg_maritime_commons")


URL_PATTERN = "%/maritime-commons/Article/%"


async def _fetch_live_dates() -> dict[str, object]:
    """Map source_url -> published_at for currently-listed maritime items."""
    async with httpx.AsyncClient(
        headers=AKAMAI_NAVIGATE_HEADERS, timeout=30
    ) as client:
        response = await client.get(USCG_NEWS_HOME, follow_redirects=True)
    if response.status_code != 200:
        logger.warning(
            "USCG live fetch returned %s; date recovery skipped",
            response.status_code,
        )
        return {}
    entries = _parse_uscg_news_html(
        response.text,
        source_key_url=USCG_NEWS_HOME,
        org_name="United States Coast Guard",
    )
    return {
        e["url"]: e["published_at"]
        for e in entries
        if e.get("record_type") == "guidance" and e.get("url")
    }


async def migrate(dry_run: bool) -> int:
    live_dates = await _fetch_live_dates()
    logger.info("Recovered %d live dates from USCG home", len(live_dates))

    async with async_session() as db:
        fed_id = (
            await db.execute(
                select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US")
            )
        ).scalar_one_or_none()
        if fed_id is None:
            logger.error("No federal jurisdiction (abbreviation='US') found; abort")
            return 1

        uscg_org_id = (
            await db.execute(
                select(Organization.id).where(Organization.name == "United States Coast Guard")
            )
        ).scalar_one_or_none()

        candidates = (
            await db.execute(
                select(PressEvent).where(PressEvent.url.like(URL_PATTERN))
            )
        ).scalars().all()
        logger.info("Found %d press_events rows matching maritime-commons URL", len(candidates))

        if not candidates:
            return 0

        existing_urls = set(
            (
                await db.execute(
                    select(GuidanceDocument.source_url).where(
                        GuidanceDocument.source_url.in_(
                            [c.url for c in candidates if c.url]
                        )
                    )
                )
            )
            .scalars()
            .all()
        )

        migrated = 0
        skipped_existing = 0
        for pe in candidates:
            if pe.url in existing_urls:
                logger.info("SKIP existing guidance row for %s", pe.url)
                skipped_existing += 1
                if not dry_run:
                    await db.execute(
                        delete(PressEvent).where(PressEvent.id == pe.id)
                    )
                continue

            effective = pe.published_at or live_dates.get(pe.url)
            category = _classify_maritime_commons(pe.title or "")

            logger.info(
                "MIGRATE %s | date=%s | cat=%s",
                pe.title[:60] if pe.title else "(no title)",
                str(effective)[:10] if effective else "NULL",
                category,
            )

            if dry_run:
                continue

            doc = GuidanceDocument(
                source_id=pe.source_id,
                jurisdiction_id=fed_id,
                organization_id=uscg_org_id,
                agency="United States Coast Guard",
                title=pe.title,
                summary=pe.summary,
                category=category,
                effective_date=effective,
                source_url=pe.url,
            )
            db.add(doc)
            await db.execute(delete(PressEvent).where(PressEvent.id == pe.id))
            migrated += 1

        if dry_run:
            logger.info(
                "DRY RUN: would migrate %d rows; %d already in guidance_documents",
                len(candidates) - skipped_existing,
                skipped_existing,
            )
            await db.rollback()
            return 0

        await db.commit()
        logger.info(
            "Migrated %d rows; %d duplicates removed from press_events",
            migrated,
            skipped_existing,
        )
    return 0


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be migrated without modifying the database",
    )
    args = parser.parse_args()
    rc = asyncio.run(migrate(dry_run=args.dry_run))
    sys.exit(rc)


if __name__ == "__main__":
    _main()
