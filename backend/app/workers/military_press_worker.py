"""Military press worker -- polls RSS feeds from defense.gov and all six branches."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

import feedparser
import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.organization import Organization
from app.models.press_event import PressEvent
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

MILITARY_FEEDS: dict[str, list[str]] = {
    "Department of Defense": [
        "https://www.defense.gov/DesktopModules/ArticleCS/RSS.ashx?max=20&ContentType=1&Site=945",
    ],
    "Department of the Army": [
        "https://www.army.mil/rss/1",
    ],
    "Department of the Navy": [
        "https://www.navy.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=1",
    ],
    "United States Marine Corps": [
        "https://www.marines.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=1",
    ],
    "Department of the Air Force": [
        "https://www.af.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=1",
    ],
    "United States Space Force": [
        "https://www.spaceforce.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=1",
    ],
    "United States Coast Guard": [
        "https://www.news.uscg.mil/rss/",
    ],
}


def _entry_id(feed_url: str, entry_link: str, entry_title: str) -> str:
    raw = f"{feed_url}|{entry_link}|{entry_title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def _parse_published(entry: dict) -> datetime | None:
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if published:
        try:
            return datetime(*published[:6])
        except (TypeError, ValueError):
            return None
    return None


class MilitaryPressWorker(BaseWorker):
    async def poll(self) -> list[dict]:
        records = await self._poll_all_feeds()
        if records:
            await self._persist(records)
        return records

    async def get_schedule(self) -> str:
        return "interval_minutes=60"

    def get_source_name(self) -> str:
        return "military_press"

    async def _poll_all_feeds(self) -> list[dict]:
        results: list[dict] = []
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for org_name, feed_urls in MILITARY_FEEDS.items():
                for feed_url in feed_urls:
                    try:
                        entries = await self._poll_feed(client, org_name, feed_url)
                        results.extend(entries)
                    except Exception:
                        logger.exception("Error polling %s feed: %s", org_name, feed_url)
        return results

    async def _poll_feed(
        self, client: httpx.AsyncClient, org_name: str, feed_url: str
    ) -> list[dict]:
        resp = await client.get(feed_url)
        resp.raise_for_status()

        parsed = feedparser.parse(resp.text)
        entries: list[dict] = []

        for entry in parsed.entries:
            title = entry.get("title", "").strip()
            link = entry.get("link", "").strip()
            summary = entry.get("summary", "").strip() or entry.get("description", "").strip()

            if not title:
                continue

            source_id = _entry_id(feed_url, link, title)
            published = _parse_published(entry)

            entries.append({
                "source_id": source_id,
                "org_name": org_name,
                "title": title,
                "summary": summary or None,
                "url": link or None,
                "published_at": published,
                "source": f"military_rss:{org_name}",
                "event_type": "press_release",
            })

        logger.info("Polled %d entries from %s (%s)", len(entries), org_name, feed_url)
        return entries

    async def _persist(self, records: list[dict]) -> int:
        async with async_session() as db:
            org_names = {r["org_name"] for r in records}
            result = await db.execute(
                select(Organization).where(Organization.name.in_(org_names))
            )
            org_map: dict[str, int] = {
                org.name: org.id for org in result.scalars().all()
            }

            existing_result = await db.execute(
                select(PressEvent.source_id).where(
                    PressEvent.source_id.in_([r["source_id"] for r in records])
                )
            )
            existing_ids = set(existing_result.scalars().all())

            created = 0
            for rec in records:
                if rec["source_id"] in existing_ids:
                    continue

                org_id = org_map.get(rec["org_name"])

                press = PressEvent(
                    source_id=rec["source_id"],
                    organization_id=org_id,
                    title=rec["title"],
                    summary=rec["summary"],
                    url=rec["url"],
                    published_at=rec["published_at"],
                    source=rec["source"],
                    event_type=rec["event_type"],
                )
                db.add(press)
                created += 1

            if created > 0:
                await db.commit()
                logger.info("Persisted %d new military press events", created)

            return created
