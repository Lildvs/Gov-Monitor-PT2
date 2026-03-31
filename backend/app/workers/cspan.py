"""C-SPAN transcript/interview worker -- polls C-SPAN RSS feeds."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

import feedparser
import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.interview import Interview
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

CSPAN_FEEDS = [
    "https://www.c-span.org/feeds/congress",
    "https://www.c-span.org/feeds/recent",
]


def _entry_id(feed_url: str, link: str, title: str) -> str:
    raw = f"cspan:{feed_url}|{link}|{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def _parse_published(entry: dict) -> datetime | None:
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if published:
        try:
            return datetime(*published[:6])
        except (TypeError, ValueError):
            return None
    return None


class CSpanWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "cspan"

    async def get_schedule(self) -> str:
        return "interval_minutes=60"

    async def poll(self) -> list[dict]:
        all_entries: list[dict] = []

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for feed_url in CSPAN_FEEDS:
                try:
                    resp = await client.get(feed_url)
                    resp.raise_for_status()
                    parsed = feedparser.parse(resp.text)

                    for entry in parsed.entries:
                        title = entry.get("title", "").strip()
                        link = entry.get("link", "").strip()
                        summary = entry.get("summary", "").strip() or entry.get("description", "").strip()

                        if not title:
                            continue

                        all_entries.append({
                            "source_id": _entry_id(feed_url, link, title),
                            "title": title,
                            "summary": summary or None,
                            "video_url": link or None,
                            "transcript_url": None,
                            "published_at": _parse_published(entry),
                            "source": "C-SPAN",
                        })
                except Exception:
                    logger.exception("Error polling C-SPAN feed: %s", feed_url)

        if not all_entries:
            return []

        async with async_session() as session:
            existing_result = await session.execute(
                select(Interview.source_id).where(
                    Interview.source_id.in_([e["source_id"] for e in all_entries])
                )
            )
            existing_ids = {row for row in existing_result.scalars().all()}

            created = 0
            for rec in all_entries:
                if rec["source_id"] in existing_ids:
                    continue

                interview = Interview(
                    source_id=rec["source_id"],
                    title=rec["title"],
                    summary=rec["summary"],
                    video_url=rec["video_url"],
                    transcript_url=rec["transcript_url"],
                    interview_date=rec["published_at"],
                    source=rec["source"],
                )
                session.add(interview)
                created += 1

            if created > 0:
                await session.commit()
                logger.info("Persisted %d new C-SPAN interviews", created)

        return all_entries
