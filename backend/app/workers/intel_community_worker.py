"""Intel community worker -- scrapes public pages from NSA, ODNI, CIA, DIA, NGA, NRO, FBI intel."""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from urllib.parse import urljoin

import feedparser
import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.database import async_session
from app.dateutils import parse_rss_event_date
from app.models.organization import Organization, OrganizationFeed
from app.models.press_event import PressEvent
from app.workers.akamai_navigate_headers import AKAMAI_NAVIGATE_HEADERS
from app.workers.base import BaseWorker
from app.workers.stealth_browser import StealthBrowser

logger = logging.getLogger(__name__)

INTEL_FEEDS: dict[str, list[str]] = {
    "National Security Agency": [
        "https://www.nsa.gov/Press-Room/Press-Releases-Statements/",
        "https://www.nsa.gov/Press-Room/Cybersecurity-Advisories-Guidance/",
    ],
    "Office of the Director of National Intelligence": [
        "https://www.dni.gov/index.php?option=com_osintelligencereports&view=reports&format=feed&type=rss",
    ],
    "Central Intelligence Agency": [
        "https://www.cia.gov/stories/news/",
        "https://www.cia.gov/stories/press-releases-and-statements/",
        "https://www.cia.gov/stories/speeches-and-transcripts/",
    ],
    "National Reconnaissance Office": [
        "https://www.nro.gov/news-media-featured-stories/",
        "https://www.nro.gov/news-media-featured-stories/news-media-press-releases/",
    ],
}

HTML_SCRAPE_CONFIGS: dict[str, dict[str, str]] = {
    "https://www.nsa.gov/Press-Room/Press-Releases-Statements/": {
        "item": "article, .press-release-item, .views-row, li.item",
        "title": "h2 a, h3 a, a",
        "date": "time, .date, span.date",
    },
    "https://www.nsa.gov/Press-Room/Cybersecurity-Advisories-Guidance/": {
        "item": "article, .advisory-item, .views-row, li.item",
        "title": "h2 a, h3 a, a",
        "date": "time, .date, span.date",
    },
}

BROWSER_MODE_URLS: set[str] = {
    "https://www.nsa.gov/Press-Room/Press-Releases-Statements/",
    "https://www.nsa.gov/Press-Room/Cybersecurity-Advisories-Guidance/",
}

_AKAMAI_HEADER_URLS: set[str] = {
    "https://www.nro.gov/news-media-featured-stories/",
    "https://www.nro.gov/news-media-featured-stories/news-media-press-releases/",
}

_EVENT_TYPE_MAP: dict[str, str] = {
    "https://www.cia.gov/stories/news/": "intel_news",
    "https://www.cia.gov/stories/press-releases-and-statements/": "intel_press_release",
    "https://www.cia.gov/stories/speeches-and-transcripts/": "intel_speech",
    "https://www.nro.gov/news-media-featured-stories/": "intel_news",
    "https://www.nro.gov/news-media-featured-stories/news-media-press-releases/": "intel_press_release",
}

_NRO_DATE_RE = re.compile(
    r"^((?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December)\s+\d{1,2},\s+\d{4})"
)

_CIA_GATSBY_HASHES: dict[str, str] = {
    "https://www.cia.gov/stories/news/": "493428172",
    "https://www.cia.gov/stories/press-releases-and-statements/": "2624372690",
    "https://www.cia.gov/stories/speeches-and-transcripts/": "3912119343",
}

_CIA_BASE = "https://www.cia.gov"


def _scrape_html(
    html: str,
    feed_url: str,
    org_name: str,
    org_id: int | None,
    cfg: dict[str, str],
    *,
    event_type: str = "intel_release",
) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    items = soup.select(cfg["item"])
    records: list[dict] = []
    for item in items[:25]:
        title_el = item.select_one(cfg["title"])
        if not title_el:
            continue
        title = title_el.get_text(strip=True)
        if not title or len(title) < 10:
            continue
        link = ""
        if title_el.name == "a" and title_el.get("href"):
            link = urljoin(feed_url, title_el["href"])
        elif (a := title_el.find("a", href=True)):
            link = urljoin(feed_url, a["href"])
        date_el = item.select_one(cfg["date"])
        published = None
        if date_el:
            date_text = date_el.get_text(strip=True)
            published = _try_parse_date(date_text)
        records.append({
            "source_id": _entry_id(feed_url, link, title),
            "organization_id": org_id,
            "title": title,
            "summary": None,
            "url": link or None,
            "published_at": published,
            "source": f"intel:{org_name}",
            "event_type": event_type,
        })
    return records


async def _fetch_cia_gatsby(
    client: httpx.AsyncClient,
    feed_url: str,
    org_name: str,
    org_id: int | None,
    event_type: str,
) -> list[dict]:
    """Fetch CIA stories from their Gatsby static JSON data API.

    CIA.gov is a Gatsby SPA that blocks headless browsers via WAF but
    serves its content data as static JSON at predictable endpoints.
    """
    gatsby_hash = _CIA_GATSBY_HASHES.get(feed_url)
    if not gatsby_hash:
        return []

    json_url = f"{_CIA_BASE}/page-data/sq/d/{gatsby_hash}.json"
    resp = await client.get(json_url)
    resp.raise_for_status()
    payload = resp.json()

    nodes = payload.get("data", {}).get("items", {}).get("nodes", [])
    if not nodes:
        logger.warning("CIA Gatsby JSON returned 0 nodes for %s", feed_url)
        return []

    records: list[dict] = []
    for node in nodes[:50]:
        title = node.get("title", "").strip()
        uri = node.get("uri", "")
        raw_date = node.get("overridePublishDate") or node.get("date", "")

        if not title or len(title) < 10:
            continue

        link = urljoin(_CIA_BASE, uri) if uri else None
        published = _parse_iso_date(raw_date) if raw_date else None

        records.append({
            "source_id": _entry_id(feed_url, link or "", title),
            "organization_id": org_id,
            "title": title,
            "summary": None,
            "url": link,
            "published_at": published,
            "source": f"intel:{org_name}",
            "event_type": event_type,
        })

    logger.info(
        "CIA Gatsby JSON: %d items from %s", len(records), feed_url,
    )
    return records


def _parse_iso_date(text: str) -> datetime | None:
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


async def _fetch_nro_akamai(
    client: httpx.AsyncClient,
    feed_url: str,
    org_name: str,
    org_id: int | None,
    event_type: str,
) -> list[dict]:
    """Fetch NRO news/press releases using Akamai-bypass headers.

    NRO's Akamai WAF blocks requests missing Sec-Fetch-* and sec-ch-ua
    headers. Sending the full set of modern browser metadata headers
    bypasses the WAF without needing a real browser.
    """
    resp = await client.get(feed_url, headers=AKAMAI_NAVIGATE_HEADERS)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "lxml")
    article_links = soup.find_all(
        "a", href=re.compile(r"nro\.gov.*Article/\d+/"),
    )

    records: list[dict] = []
    seen_urls: set[str] = set()
    for a_tag in article_links[:25]:
        href = a_tag["href"]
        if href in seen_urls or "dma.mil" in href:
            continue
        seen_urls.add(href)

        headline_el = a_tag.select_one("span.headline")
        date_el = a_tag.select_one("span.article-publish-date")
        summary_el = a_tag.select_one("span.summary")

        if headline_el:
            title = headline_el.get_text(strip=True)
        else:
            raw_text = a_tag.get_text(strip=True)
            m = _NRO_DATE_RE.match(raw_text)
            title = raw_text[len(m.group(1)):].strip() if m else raw_text

        published = None
        if date_el:
            published = _try_parse_date(date_el.get_text(strip=True))
        elif (m := _NRO_DATE_RE.match(a_tag.get_text(strip=True))):
            published = _try_parse_date(m.group(1))

        summary = summary_el.get_text(strip=True) if summary_el else None

        if not title or len(title) < 10:
            continue

        link = href if href.startswith("http") else urljoin(feed_url, href)
        records.append({
            "source_id": _entry_id(feed_url, link, title),
            "organization_id": org_id,
            "title": title,
            "summary": summary,
            "url": link,
            "published_at": published,
            "source": f"intel:{org_name}",
            "event_type": event_type,
        })

    logger.info("NRO Akamai bypass: %d items from %s", len(records), feed_url)
    return records


def _try_parse_date(text: str) -> datetime | None:
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


def _entry_id(feed_url: str, link: str, title: str) -> str:
    raw = f"intel:{feed_url}|{link}|{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


class IntelCommunityWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "intel_community"

    async def get_schedule(self) -> str:
        return "interval_minutes=120"

    async def poll(self) -> list[dict]:
        all_records: list[dict] = []

        async with async_session() as session:
            feeds_result = await session.execute(
                select(OrganizationFeed).where(
                    OrganizationFeed.content_type.in_(["intel", "advisory", "press"]),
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

        for org_name, urls in INTEL_FEEDS.items():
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

        async with httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
        ) as client:
            for org_name, feed_url, org_id in combined_feeds:
                try:
                    resolved_org_id = org_id or org_name_to_id.get(org_name)
                    event_type = _EVENT_TYPE_MAP.get(feed_url, "intel_release")

                    if feed_url in _CIA_GATSBY_HASHES:
                        records = await _fetch_cia_gatsby(
                            client, feed_url, org_name,
                            resolved_org_id, event_type,
                        )
                        all_records.extend(records)
                        continue

                    if feed_url in _AKAMAI_HEADER_URLS:
                        records = await _fetch_nro_akamai(
                            client, feed_url, org_name,
                            resolved_org_id, event_type,
                        )
                        all_records.extend(records)
                        continue

                    if feed_url in BROWSER_MODE_URLS:
                        result = await StealthBrowser.fetch_and_alert(
                            feed_url,
                            source_name=f"intel:{org_name}",
                            browser_only=True,
                        )
                        if result.success and result.html:
                            scrape_cfg = HTML_SCRAPE_CONFIGS.get(feed_url)
                            if scrape_cfg:
                                records = _scrape_html(
                                    result.html, feed_url, org_name,
                                    resolved_org_id, scrape_cfg,
                                    event_type=event_type,
                                )
                                all_records.extend(records)
                        continue

                    resp = await client.get(feed_url)
                    resp.raise_for_status()

                    scrape_cfg = HTML_SCRAPE_CONFIGS.get(feed_url)
                    if scrape_cfg and "xml" not in resp.headers.get("content-type", ""):
                        records = _scrape_html(
                            resp.text, feed_url, org_name, resolved_org_id, scrape_cfg,
                            event_type=event_type,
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
                                "url": link or None,
                                "published_at": parse_rss_event_date(entry),
                                "source": f"intel:{org_name}",
                                "event_type": event_type,
                            })
                except Exception:
                    logger.exception("Error polling intel feed: %s (%s)", org_name, feed_url)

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
                logger.info("Persisted %d new intel community press events", created)

        return all_records
