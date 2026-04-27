"""Congressional testimony worker -- committee feeds and agency testimony pages."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from urllib.parse import urljoin

import feedparser
import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.database import async_session
from app.dateutils import parse_html_event_date, parse_rss_event_date, parse_us_human_date
from app.models.congressional_testimony import CongressionalTestimony
from app.models.organization import Organization, OrganizationFeed
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

COMMITTEE_FEEDS: dict[str, str] = {
    "Senate Armed Services Committee": "https://www.armed-services.senate.gov/hearings?format=rss",
    "Senate Intelligence Committee": "https://www.intelligence.senate.gov/hearings?format=rss",
    "Senate Homeland Security Committee": "https://www.hsgac.senate.gov/hearings?format=rss",
    "Senate Judiciary Committee": "https://www.judiciary.senate.gov/hearings?format=rss",
    "House Judiciary Committee": "https://judiciary.house.gov/calendar/?format=rss",
    "Senate Hearings (All Committees)": "https://www.senate.gov/general/committee_schedules/hearings.xml",
}

HTML_COMMITTEE_PAGES: dict[str, dict[str, str]] = {
    "House Armed Services Committee": {
        "url": "https://armedservices.house.gov/calendar/?EventTypeID=214",
        "item": "article, .views-row, li.hearing-item, div.card, tr",
        "title": "h2 a, h3 a, a, td a",
        "date": "time, .date, span.date, td",
    },
    "House Intelligence Committee": {
        "url": "https://intelligence.house.gov/event-category/hearings/",
        "item": "article, .views-row, li.event-item, div.card",
        "title": "h2 a, h3 a, a",
        "date": "time, .date, span.date",
    },
}


def _entry_id(feed_url: str, link: str, title: str) -> str:
    raw = f"testimony:{feed_url}|{link}|{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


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

                        # Senate committee feeds embed the hearing date in the title
                        # (e.g., "Hearing on X -- January 14, 2026"). RSS pubDate
                        # is when the entry was syndicated, not when the hearing is.
                        hearing_date = (
                            parse_us_human_date(title)
                            or parse_us_human_date(summary)
                            or parse_rss_event_date(entry)
                        )
                        if hearing_date is None:
                            logger.debug(
                                "testimony: no date extracted for %s -- %s",
                                committee_name, title[:80],
                            )
                        all_records.append({
                            "source_id": _entry_id(feed_url, link, title),
                            "organization_id": org_id,
                            "committee": committee_name,
                            "title": title,
                            "summary": summary or None,
                            "testimony_date": hearing_date,
                            "transcript_url": link or None,
                        })
                except Exception:
                    logger.exception(
                        "Error polling testimony feed: %s (%s)", committee_name, feed_url
                    )

            for committee_name, cfg in HTML_COMMITTEE_PAGES.items():
                try:
                    resp = await client.get(cfg["url"])
                    resp.raise_for_status()
                    soup = BeautifulSoup(resp.text, "lxml")
                    items = soup.select(cfg["item"])
                    for item in items[:25]:
                        title_el = item.select_one(cfg["title"])
                        if not title_el:
                            continue
                        title = title_el.get_text(strip=True)
                        if not title or len(title) < 10:
                            continue
                        link = ""
                        if title_el.name == "a" and title_el.get("href"):
                            link = urljoin(cfg["url"], title_el["href"])
                        elif (a := title_el.find("a", href=True)):
                            link = urljoin(cfg["url"], a["href"])
                        date_el = item.select_one(cfg["date"])
                        testimony_date = None
                        if date_el:
                            testimony_date = parse_html_event_date(
                                date_el.get_text(strip=True),
                                ("%B %d, %Y", "%b %d, %Y", "%m/%d/%Y"),
                            )
                        all_records.append({
                            "source_id": _entry_id(cfg["url"], link, title),
                            "organization_id": None,
                            "committee": committee_name,
                            "title": title,
                            "summary": None,
                            "testimony_date": testimony_date,
                            "transcript_url": link or None,
                        })
                except Exception:
                    logger.exception(
                        "Error scraping testimony page: %s", committee_name,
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
            seen_ids: set[str] = set()
            for rec in all_records:
                sid = rec["source_id"]
                if sid in existing_ids or sid in seen_ids:
                    continue
                seen_ids.add(sid)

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
                try:
                    await session.commit()
                    logger.info("Persisted %d new congressional testimony records", created)
                except IntegrityError:
                    await session.rollback()
                    logger.debug("Duplicate testimony records skipped")

        return all_records
