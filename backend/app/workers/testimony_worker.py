"""Congressional testimony worker -- committee feeds and agency testimony pages."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

import feedparser
import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.congressional_testimony import CongressionalTestimony
from app.models.organization import Organization, OrganizationFeed
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

COMMITTEE_FEEDS: dict[str, str] = {
    "Senate Armed Services Committee": "https://www.armed-services.senate.gov/hearings?format=rss",
    "Senate Intelligence Committee": "https://www.intelligence.senate.gov/hearings?format=rss",
    "House Armed Services Committee": "https://armedservices.house.gov/hearings?format=rss",
    "House Intelligence Committee": "https://intelligence.house.gov/calendar/?format=rss",
    "Senate Homeland Security Committee": "https://www.hsgac.senate.gov/hearings?format=rss",
    "Senate Judiciary Committee": "https://www.judiciary.senate.gov/hearings?format=rss",
    "House Judiciary Committee": "https://judiciary.house.gov/calendar/?format=rss",
    "Senate Appropriations Committee": "https://www.appropriations.senate.gov/hearings?format=rss",
}


def _entry_id(feed_url: str, link: str, title: str) -> str:
    raw = f"testimony:{feed_url}|{link}|{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def _parse_published(entry: dict) -> datetime | None:
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if published:
        try:
            return datetime(*published[:6])
        except (TypeError, ValueError):
            return None
    return None


class TestimonyWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "testimony"

    async def get_schedule(self) -> str:
        return "interval_minutes=120"

    async def poll(self) -> list[dict]:
        all_records: list[dict] = []

        async with async_session() as session:
            feeds_result = await session.execute(
                select(OrganizationFeed).where(
                    OrganizationFeed.content_type == "testimony",
                    OrganizationFeed.is_active == True,  # noqa: E712
                )
            )
            db_feeds = feeds_result.scalars().all()

            org_ids_from_db = {f.organization_id for f in db_feeds}
            if org_ids_from_db:
                orgs_result = await session.execute(
                    select(Organization).where(Organization.id.in_(org_ids_from_db))
                )
                org_map_db: dict[int, str] = {
                    o.id: o.name for o in orgs_result.scalars().all()
                }
            else:
                org_map_db = {}

        combined_feeds: list[tuple[str, str, int | None]] = []

        for committee, url in COMMITTEE_FEEDS.items():
            combined_feeds.append((committee, url, None))

        for feed in db_feeds:
            org_name = org_map_db.get(feed.organization_id, "Unknown")
            combined_feeds.append((org_name, feed.feed_url, feed.organization_id))

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for committee_name, feed_url, org_id in combined_feeds:
                try:
                    resp = await client.get(feed_url)
                    resp.raise_for_status()
                    parsed = feedparser.parse(resp.text)

                    for entry in parsed.entries:
                        title = entry.get("title", "").strip()
                        link = entry.get("link", "").strip()
                        summary = entry.get("summary", "").strip()

                        if not title:
                            continue

                        all_records.append({
                            "source_id": _entry_id(feed_url, link, title),
                            "organization_id": org_id,
                            "committee": committee_name,
                            "title": title,
                            "summary": summary or None,
                            "testimony_date": _parse_published(entry),
                            "transcript_url": link or None,
                        })
                except Exception:
                    logger.exception(
                        "Error polling testimony feed: %s (%s)", committee_name, feed_url
                    )

        if not all_records:
            return []

        async with async_session() as session:
            existing_result = await session.execute(
                select(CongressionalTestimony.source_id).where(
                    CongressionalTestimony.source_id.in_(
                        [r["source_id"] for r in all_records]
                    )
                )
            )
            existing_ids = set(existing_result.scalars().all())

            created = 0
            for rec in all_records:
                if rec["source_id"] in existing_ids:
                    continue

                testimony = CongressionalTestimony(
                    organization_id=rec["organization_id"],
                    source_id=rec["source_id"],
                    committee=rec["committee"],
                    title=rec["title"],
                    summary=rec["summary"],
                    testimony_date=rec["testimony_date"],
                    transcript_url=rec["transcript_url"],
                )
                session.add(testimony)
                created += 1

            if created > 0:
                await session.commit()
                logger.info("Persisted %d new congressional testimony records", created)

        return all_records
