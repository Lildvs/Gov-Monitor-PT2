"""Org-aware RSS harvester -- pulls feeds from organization_feeds table for press/news content."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

import feedparser
import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.organization import Organization, OrganizationFeed
from app.models.press_event import PressEvent
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)


def _entry_id(feed_url: str, link: str, title: str) -> str:
    raw = f"rss:{feed_url}|{link}|{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def _parse_published(entry: dict) -> datetime | None:
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if published:
        try:
            return datetime(*published[:6])
        except (TypeError, ValueError):
            return None
    return None


class RssHarvesterWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "rss_harvester"

    async def get_schedule(self) -> str:
        return "interval_minutes=30"

    async def poll(self) -> list[dict]:
        all_records: list[dict] = []

        async with async_session() as session:
            feeds_result = await session.execute(
                select(OrganizationFeed).where(
                    OrganizationFeed.content_type.in_(["press", "news"]),
                    OrganizationFeed.is_active == True,  # noqa: E712
                )
            )
            feeds = feeds_result.scalars().all()

            if not feeds:
                logger.info("No active press/news feeds found in organization_feeds")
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
                    source_label = org.abbreviation or org.name if org else "Unknown"

                    for entry in parsed.entries:
                        title = entry.get("title", "").strip()
                        link = entry.get("link", "").strip()
                        summary = entry.get("summary", "").strip()

                        if not title:
                            continue

                        all_records.append({
                            "source_id": _entry_id(feed.feed_url, link, title),
                            "organization_id": feed.organization_id,
                            "title": title,
                            "summary": summary or None,
                            "url": link or None,
                            "published_at": _parse_published(entry),
                            "source": f"rss:{source_label}",
                            "event_type": feed.content_type,
                        })
                except Exception:
                    logger.exception("Error polling RSS feed: %s", feed.feed_url)

        if not all_records:
            return []

        async with async_session() as session:
            existing_result = await session.execute(
                select(PressEvent.source_id).where(
                    PressEvent.source_id.in_([r["source_id"] for r in all_records])
                )
            )
            existing_ids = set(existing_result.scalars().all())

            created = 0
            for rec in all_records:
                if rec["source_id"] in existing_ids:
                    continue

                press = PressEvent(
                    source_id=rec["source_id"],
                    organization_id=rec["organization_id"],
                    title=rec["title"],
                    summary=rec["summary"],
                    url=rec["url"],
                    published_at=rec["published_at"],
                    source=rec["source"],
                    event_type=rec["event_type"],
                )
                session.add(press)
                created += 1

            if created > 0:
                await session.commit()
                logger.info("Persisted %d new RSS press events", created)

        return all_records
