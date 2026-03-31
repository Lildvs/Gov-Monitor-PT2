"""Org-aware guidance document scraper -- pulls feeds from organization_feeds table."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

import feedparser
import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.guidance_document import GuidanceDocument
from app.models.jurisdiction import Jurisdiction
from app.models.organization import Organization, OrganizationFeed
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)


def _entry_id(feed_url: str, link: str, title: str) -> str:
    raw = f"guidance:{feed_url}|{link}|{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def _parse_published(entry: dict) -> datetime | None:
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if published:
        try:
            return datetime(*published[:6])
        except (TypeError, ValueError):
            return None
    return None


class GuidanceScraperWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "guidance_scraper"

    async def get_schedule(self) -> str:
        return "interval_minutes=120"

    async def poll(self) -> list[dict]:
        all_records: list[dict] = []

        async with async_session() as session:
            r = await session.execute(
                select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US")
            )
            federal_id = r.scalar_one_or_none()
            if federal_id is None:
                logger.error('Jurisdiction "US" not found')
                return []

            feeds_result = await session.execute(
                select(OrganizationFeed).where(
                    OrganizationFeed.content_type == "guidance",
                    OrganizationFeed.is_active == True,  # noqa: E712
                )
            )
            feeds = feeds_result.scalars().all()

            if not feeds:
                logger.info("No active guidance feeds found in organization_feeds")
                return []

            org_ids = {f.organization_id for f in feeds}
            orgs_result = await session.execute(
                select(Organization).where(Organization.id.in_(org_ids))
            )
            org_map: dict[int, Organization] = {
                o.id: o for o in orgs_result.scalars().all()
            }

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for feed in feeds:
                try:
                    resp = await client.get(feed.feed_url)
                    resp.raise_for_status()
                    parsed = feedparser.parse(resp.text)

                    org = org_map.get(feed.organization_id)
                    agency_name = org.abbreviation or org.name if org else "Unknown"

                    for entry in parsed.entries:
                        title = entry.get("title", "").strip()
                        link = entry.get("link", "").strip()
                        summary = entry.get("summary", "").strip()

                        if not title:
                            continue

                        all_records.append({
                            "source_id": _entry_id(feed.feed_url, link, title),
                            "organization_id": feed.organization_id,
                            "agency": agency_name,
                            "title": title,
                            "summary": summary or None,
                            "source_url": link or None,
                            "effective_date": _parse_published(entry),
                        })
                except Exception:
                    logger.exception("Error polling guidance feed: %s", feed.feed_url)

        if not all_records:
            return []

        async with async_session() as session:
            r = await session.execute(
                select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US")
            )
            federal_id = r.scalar_one_or_none() or 1

            existing_result = await session.execute(
                select(GuidanceDocument.source_id).where(
                    GuidanceDocument.source_id.in_([r["source_id"] for r in all_records])
                )
            )
            existing_ids = set(existing_result.scalars().all())

            created = 0
            for rec in all_records:
                if rec["source_id"] in existing_ids:
                    continue

                doc = GuidanceDocument(
                    jurisdiction_id=federal_id,
                    organization_id=rec["organization_id"],
                    source_id=rec["source_id"],
                    agency=rec["agency"],
                    title=rec["title"],
                    summary=rec["summary"],
                    source_url=rec["source_url"],
                    effective_date=rec["effective_date"],
                )
                session.add(doc)
                created += 1

            if created > 0:
                await session.commit()
                logger.info("Persisted %d new guidance documents", created)

        return all_records
