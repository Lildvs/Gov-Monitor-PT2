"""Military press worker -- polls RSS feeds from defense.gov and all six branches."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from urllib.parse import urljoin

import feedparser
import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.database import async_session
from app.dateutils import parse_rss_event_date
from app.models.guidance_document import GuidanceDocument
from app.models.jurisdiction import Jurisdiction
from app.models.organization import Organization
from app.models.press_event import PressEvent
from app.workers.akamai_navigate_headers import AKAMAI_NAVIGATE_HEADERS
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

USCG_NEWS_HOME = "https://www.news.uscg.mil/"


def _uscg_effective_fetch_url(feed_url: str) -> str:
    """DCO /RSS/ is an empty placeholder; Coast Guard news lives on news.uscg.mil."""
    if "dco.uscg.mil" in feed_url and "/RSS" in feed_url:
        return USCG_NEWS_HOME
    return feed_url


def _uscg_uses_akamai_headers(feed_url: str) -> bool:
    return "uscg.mil" in feed_url.lower()


def _uscg_news_html_scrape(feed_url: str) -> bool:
    eff = _uscg_effective_fetch_url(feed_url)
    return "news.uscg.mil" in eff and "rss.ashx" not in eff.lower()


def _parse_uscg_eyebrow_date(text: str) -> datetime | None:
    text = text.strip().rstrip("\u00b7").strip()
    for fmt in ("%b. %d, %Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


# Maritime Commons items are routed to GuidanceDocument because they are
# advisories/policies/notifications addressed to the regulated maritime
# industry, not press releases for general consumption. The classification
# below maps an item title to a GuidanceDocument.category value.
_MARITIME_CATEGORY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("advisory", "advisory"),
    ("guidance", "guidance"),
    ("policy", "policy"),
    ("notification", "notice"),
    ("notice", "notice"),
    ("solicitation", "notice"),
    ("requirement", "policy"),
    ("revocation", "advisory"),
    ("exemption", "advisory"),
)

# Length guard: well-formed USCG eyebrow date strings (e.g. "Feb. 12, 2026"
# / "April 16, 2026") are <= 32 chars including trailing punctuation. Any
# longer sibling text is body content and must not be parsed as a date.
_MARITIME_DATE_LENGTH_GUARD = 32


def _classify_maritime_commons(title: str) -> str:
    """Map a Maritime Commons item title to a GuidanceDocument.category."""
    lowered = title.lower()
    for needle, category in _MARITIME_CATEGORY_KEYWORDS:
        if needle in lowered:
            return category
    return "bulletin"


def _extract_maritime_sibling_date(item_div) -> datetime | None:
    """Find a date in the previous, then next, sibling div of a Maritime
    Commons ``<div class='item'>`` block.

    The DNN ``dash-news-releases`` module emits the date in a sibling div
    (typically immediately preceding the item, but template variants exist
    where it follows). Returns None when neither sibling is parseable —
    upstream code keeps the entry but with ``published_at = None``.
    """
    if item_div is None:
        return None
    for candidate in (
        item_div.find_previous_sibling(),
        item_div.find_next_sibling(),
    ):
        if candidate is None or candidate.name != "div":
            continue
        # Skip the next div.item itself when scanning forward.
        candidate_classes = candidate.get("class") or []
        if "item" in candidate_classes:
            continue
        text = candidate.get_text(strip=True)
        if not text or len(text) > _MARITIME_DATE_LENGTH_GUARD:
            continue
        parsed = _parse_uscg_eyebrow_date(text)
        if parsed is not None:
            return parsed
    return None


def _parse_uscg_news_html(
    html: str,
    *,
    source_key_url: str,
    org_name: str,
) -> list[dict]:
    """Parse the USCG news homepage.

    Two distinct content blocks coexist on news.uscg.mil:

    1. **Top "card grid"** (``a.dod2-card``) — public press releases with
       the date inline in ``.dod2-object-eyebrow-date``. Routed to
       ``PressEvent`` (``record_type='press'``).

    2. **Maritime Commons DNN module** (``div.item span.title a``) —
       maritime industry advisories / policies / notifications. The date
       lives in a sibling ``<div>`` of each ``div.item`` wrapper. Routed
       to ``GuidanceDocument`` (``record_type='guidance'``) with a
       title-derived ``category``.

    Each returned entry carries a ``record_type`` discriminator so
    ``_persist`` can dispatch to the correct table.
    """
    soup = BeautifulSoup(html, "lxml")
    entries: list[dict] = []
    seen_links: set[str] = set()

    for a in soup.select("a.dod2-card[href]"):
        href = a["href"].strip()
        if "/Article/" not in href or href in seen_links:
            continue
        seen_links.add(href)
        title_el = a.select_one("h3.dod2-card__title")
        title = (title_el.get_text(strip=True) if title_el else "").replace("\u200b", "").strip()
        if not title or len(title) < 8:
            continue
        date_el = a.select_one(".dod2-object-eyebrow-date")
        published = None
        if date_el:
            raw_d = date_el.get_text(strip=True).split("\u00a0")[0]
            published = _parse_uscg_eyebrow_date(raw_d)
        desc_el = a.select_one(".dod2-card__description span")
        summary = desc_el.get_text(strip=True) if desc_el else None
        link = href if href.startswith("http") else urljoin(source_key_url, href)
        entries.append({
            "source_id": _entry_id(source_key_url, link, title),
            "org_name": org_name,
            "title": title,
            "summary": summary or None,
            "url": link,
            "published_at": published,
            "source": f"military_rss:{org_name}",
            "event_type": "press_release",
            "record_type": "press",
        })

    # Tightened selector ``div.item span.title a[href]`` skips stray
    # span.title links from unrelated widgets (search bars, footers).
    for a in soup.select("div.item span.title a[href]"):
        href = a["href"].strip()
        if "/Article/" not in href or href in seen_links:
            continue
        seen_links.add(href)
        title = a.get_text(strip=True).replace("\u200b", "").strip()
        if not title or len(title) < 8:
            continue

        item_div = a.find_parent("div", class_="item")
        published = _extract_maritime_sibling_date(item_div)

        link = href if href.startswith("http") else urljoin(source_key_url, href)
        entries.append({
            "source_id": _entry_id(source_key_url, link, title),
            "org_name": org_name,
            "title": title,
            "summary": None,
            "url": link,
            "published_at": published,
            "source": f"military_rss:{org_name}",
            "event_type": "maritime_commons",
            "record_type": "guidance",
            "category": _classify_maritime_commons(title),
        })

    logger.info("USCG news scrape: %d entries from %s", len(entries), source_key_url)
    return entries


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
        USCG_NEWS_HOME,
    ],
}


def _entry_id(feed_url: str, entry_link: str, entry_title: str) -> str:
    raw = f"{feed_url}|{entry_link}|{entry_title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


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
        fetch_url = _uscg_effective_fetch_url(feed_url)
        headers = AKAMAI_NAVIGATE_HEADERS if _uscg_uses_akamai_headers(feed_url) else None

        resp = await client.get(fetch_url, headers=headers)
        resp.raise_for_status()

        if _uscg_news_html_scrape(feed_url):
            source_key = USCG_NEWS_HOME if org_name == "United States Coast Guard" else feed_url
            return _parse_uscg_news_html(
                resp.text, source_key_url=source_key, org_name=org_name,
            )

        parsed = feedparser.parse(resp.text)
        entries: list[dict] = []

        for entry in parsed.entries:
            title = entry.get("title", "").strip()
            link = entry.get("link", "").strip()
            summary = entry.get("summary", "").strip() or entry.get("description", "").strip()

            if not title:
                continue

            source_id = _entry_id(feed_url, link, title)
            published = parse_rss_event_date(entry)

            entries.append({
                "source_id": source_id,
                "org_name": org_name,
                "title": title,
                "summary": summary or None,
                "url": link or None,
                "published_at": published,
                "source": f"military_rss:{org_name}",
                "event_type": "press_release",
                "record_type": "press",
            })

        logger.info("Polled %d entries from %s (%s)", len(entries), org_name, feed_url)
        return entries

    async def _persist(self, records: list[dict]) -> int:
        """Dispatch records by ``record_type`` to PressEvent or GuidanceDocument.

        USCG Maritime Commons items are surfaced as ``record_type='guidance'``
        and routed to the ``guidance_documents`` table; everything else is a
        press release. Records missing the discriminator default to press for
        backwards compatibility with all non-USCG feeds.
        """
        press_records = [r for r in records if r.get("record_type", "press") == "press"]
        guidance_records = [r for r in records if r.get("record_type") == "guidance"]

        created = 0
        async with async_session() as db:
            org_names = {r["org_name"] for r in records}
            org_result = await db.execute(
                select(Organization).where(Organization.name.in_(org_names))
            )
            org_map: dict[str, int] = {
                org.name: org.id for org in org_result.scalars().all()
            }

            created += await self._persist_press(db, press_records, org_map)
            created += await self._persist_guidance(db, guidance_records, org_map)

            if created > 0:
                await db.commit()
                logger.info("Persisted %d new military records", created)

            return created

    async def _persist_press(
        self,
        db,
        records: list[dict],
        org_map: dict[str, int],
    ) -> int:
        if not records:
            return 0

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

        return created

    async def _persist_guidance(
        self,
        db,
        records: list[dict],
        org_map: dict[str, int],
    ) -> int:
        """Persist Maritime Commons items as ``GuidanceDocument`` rows.

        Resolves the federal jurisdiction (abbreviation='US') once per call
        and skips any record whose ``source_id`` already exists in the
        ``guidance_documents`` table (idempotent re-poll).
        """
        if not records:
            return 0

        fed_result = await db.execute(
            select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US")
        )
        federal_id = fed_result.scalar_one_or_none()
        if federal_id is None:
            logger.error(
                "GuidanceDocument persistence skipped: no Jurisdiction with "
                "abbreviation='US' found; %d records dropped",
                len(records),
            )
            return 0

        existing_result = await db.execute(
            select(GuidanceDocument.source_id).where(
                GuidanceDocument.source_id.in_([r["source_id"] for r in records])
            )
        )
        existing_ids = set(existing_result.scalars().all())

        created = 0
        for rec in records:
            if rec["source_id"] in existing_ids:
                continue

            doc = GuidanceDocument(
                source_id=rec["source_id"],
                jurisdiction_id=federal_id,
                organization_id=org_map.get(rec["org_name"]),
                agency=rec["org_name"],
                title=rec["title"],
                summary=rec.get("summary"),
                category=rec.get("category"),
                effective_date=rec.get("published_at"),
                source_url=rec.get("url"),
            )
            db.add(doc)
            created += 1

        return created
