"""Military directives worker -- polls branch directive pages/RSS, writes to military_directives table."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from urllib.parse import urljoin

import feedparser
import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.database import async_session
from app.dateutils import parse_rss_event_date
from app.models.military_directive import MilitaryDirective
from app.models.organization import Organization, OrganizationFeed
from app.workers.base import BaseWorker
from app.workers.stealth_browser import StealthBrowser

logger = logging.getLogger(__name__)

BROWSER_MODE_URLS: set[str] = {
    "https://www.esd.whs.mil/Directives/Recent-Publications/",
}

DIRECTIVE_FEEDS: dict[str, list[str]] = {
    "Department of Defense": [
        "https://www.esd.whs.mil/Directives/Recent-Publications/",
    ],
}

HTML_SCRAPE_CONFIGS: dict[str, dict[str, str]] = {
    "https://www.esd.whs.mil/Directives/Recent-Publications/": {
        "item": "table tr, article, .views-row, li.item",
        "title": "td a, h2 a, h3 a, a",
        "date": "td:last-child, time, .date",
    },
}


def _scrape_directive_html(
    html: str,
    feed_url: str,
    org_id: int | None,
    cfg: dict[str, str],
) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    items = soup.select(cfg["item"])
    records: list[dict] = []
    for item in items[:25]:
        title_el = item.select_one(cfg["title"])
        if not title_el:
            continue
        title = title_el.get_text(strip=True)
        if not title or len(title) < 5:
            continue
        link = ""
        if title_el.name == "a" and title_el.get("href"):
            link = urljoin(feed_url, title_el["href"])
        elif (a := title_el.find("a", href=True)):
            link = urljoin(feed_url, a["href"])
        date_el = item.select_one(cfg["date"])
        effective = None
        if date_el:
            for fmt in ("%B %d, %Y", "%b %d, %Y", "%m/%d/%Y", "%Y-%m-%d"):
                try:
                    effective = datetime.strptime(date_el.get_text(strip=True), fmt)
                    break
                except ValueError:
                    continue
        records.append({
            "source_id": _entry_id(feed_url, link, title),
            "organization_id": org_id,
            "title": title,
            "summary": None,
            "source_url": link or None,
            "effective_date": effective,
            "directive_type": _classify_directive_type(title),
        })
    return records


def _entry_id(feed_url: str, link: str, title: str) -> str:
    raw = f"directive:{feed_url}|{link}|{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def _classify_directive_type(title: str) -> str:
    lower = title.lower()
    if "instruction" in lower:
        return "instruction"
    if "directive" in lower:
        return "directive"
    if "manual" in lower:
        return "manual"
    if "memorandum" in lower or "memo" in lower:
        return "memorandum"
    if "order" in lower:
        return "order"
    if "policy" in lower:
        return "policy"
    return "other"


class MilitaryDirectivesWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "military_directives"

    async def get_schedule(self) -> str:
        return "interval_minutes=360"

    async def poll(self) -> list[dict]:
        all_records: list[dict] = []

        async with async_session() as session:
            feeds_result = await session.execute(
                select(OrganizationFeed).where(
                    OrganizationFeed.content_type == "directives",
                    OrganizationFeed.is_active == True,  # noqa: E712
                )
            )
            db_feeds = feeds_result.scalars().all()

            org_ids = {f.organization_id for f in db_feeds}
            if org_ids:
                orgs_result = await session.execute(
                    select(Organization).where(Organization.id.in_(org_ids))
                )
                org_map_db: dict[int, str] = {
                    o.id: o.name for o in orgs_result.scalars().all()
                }
            else:
                org_map_db = {}

        combined_feeds: list[tuple[str, str, int | None]] = []

        for org_name, urls in DIRECTIVE_FEEDS.items():
            for url in urls:
                combined_feeds.append((org_name, url, None))

        for feed in db_feeds:
            org_name = org_map_db.get(feed.organization_id, "Unknown")
            combined_feeds.append((org_name, feed.feed_url, feed.organization_id))

        async with async_session() as session:
            org_names = {name for name, _, oid in combined_feeds if oid is None}
            if org_names:
                result = await session.execute(
                    select(Organization).where(Organization.name.in_(org_names))
                )
                org_name_to_id: dict[str, int] = {
                    o.name: o.id for o in result.scalars().all()
                }
            else:
                org_name_to_id = {}

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for org_name, feed_url, org_id in combined_feeds:
                try:
                    resolved_org_id = org_id or org_name_to_id.get(org_name)

                    if feed_url in BROWSER_MODE_URLS:
                        result = await StealthBrowser.fetch_and_alert(
                            feed_url,
                            source_name=f"military_directives:{org_name}",
                            browser_only=True,
                        )
                        if result.success and result.html:
                            scrape_cfg = HTML_SCRAPE_CONFIGS.get(feed_url)
                            if scrape_cfg:
                                records = _scrape_directive_html(
                                    result.html, feed_url, resolved_org_id, scrape_cfg,
                                )
                                all_records.extend(records)
                        continue

                    resp = await client.get(feed_url)
                    resp.raise_for_status()

                    scrape_cfg = HTML_SCRAPE_CONFIGS.get(feed_url)
                    if scrape_cfg and "xml" not in resp.headers.get("content-type", ""):
                        records = _scrape_directive_html(
                            resp.text, feed_url, resolved_org_id, scrape_cfg,
                        )
                        all_records.extend(records)
                    else:
                        parsed = feedparser.parse(resp.text)
                        for entry in parsed.entries:
                            title = entry.get("title", "").strip()
                            link = entry.get("link", "").strip()
                            summary = entry.get("summary", "").strip()
                            if not title:
                                continue
                            all_records.append({
                                "source_id": _entry_id(feed_url, link, title),
                                "organization_id": resolved_org_id,
                                "title": title,
                                "summary": summary or None,
                                "source_url": link or None,
                                "effective_date": parse_rss_event_date(entry),
                                "directive_type": _classify_directive_type(title),
                            })
                except Exception:
                    logger.exception("Error polling directive feed: %s", feed_url)

        if not all_records:
            return []

        async with async_session() as session:
            existing_result = await session.execute(
                select(MilitaryDirective.source_id).where(
                    MilitaryDirective.source_id.in_([r["source_id"] for r in all_records])
                )
            )
            existing_ids = set(existing_result.scalars().all())

            created = 0
            for rec in all_records:
                if rec["source_id"] in existing_ids:
                    continue
                if rec["organization_id"] is None:
                    continue

                directive = MilitaryDirective(
                    organization_id=rec["organization_id"],
                    source_id=rec["source_id"],
                    title=rec["title"],
                    summary=rec["summary"],
                    source_url=rec["source_url"],
                    effective_date=rec["effective_date"],
                    directive_type=rec["directive_type"],
                )
                session.add(directive)
                created += 1

            if created > 0:
                await session.commit()
                logger.info("Persisted %d new military directives", created)

        return all_records
