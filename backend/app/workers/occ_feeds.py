"""OCC (Office of the Comptroller of the Currency) multi-feed worker (Phase B.6).

Polls all 6 OCC RSS feeds in one ``poll()`` call and routes each entry to the
correct destination per Q12:

| Feed slug                    | Destination          | document_type            |
|------------------------------|----------------------|--------------------------|
| occ_bulletins.xml            | guidance_documents   | bulletin                 |
| occ_news.xml                 | guidance_documents   | news_release             |
| occ-community-affairs.xml    | guidance_documents   | community_affairs        |
| occ-publications.xml         | guidance_documents   | publication              |
| occ-speeches.xml             | press_events         | speech                   |
| occ-congressional-testimony  | press_events         | testimony                |

Uses one shared ``occ.gov`` token bucket (5s) for all 6 feeds.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import feedparser

from app.dateutils import parse_rss_event_date
from app.workers.guidance_base import BaseGuidanceWorker

logger = logging.getLogger(__name__)


OCC_ORG_NAME = "Office of the Comptroller of the Currency"

# Each tuple: (feed_url, destination_table, document_type, category).
# destination_table is "guidance" or "press"; category is for guidance only.
OCC_FEEDS: tuple[tuple[str, str, str, str | None], ...] = (
    ("https://occ.gov/rss/occ_bulletins.xml", "guidance", "bulletin", "bulletin"),
    ("https://occ.gov/rss/occ_news.xml", "guidance", "news_release", "news"),
    (
        "https://occ.gov/rss/occ-community-affairs.xml",
        "guidance", "community_affairs", "community_affairs",
    ),
    (
        "https://occ.gov/rss/occ-publications.xml",
        "guidance", "publication", "publication",
    ),
    ("https://occ.gov/rss/occ-speeches.xml", "press", "speech", None),
    (
        "https://occ.gov/rss/occ-congressional-testimony.xml",
        "press", "testimony", None,
    ),
)

# Match the trailing OCC bulletin number, e.g.:
#   /news-issuances/bulletins/2026/bulletin-2026-12.html  => 2026-12
_BULLETIN_RX = re.compile(r"bulletin-(\d{4}-\d+)\.html?$", re.IGNORECASE)
# Match generic OCC issuance NR or PR identifiers, e.g.:
#   /news-issuances/news-releases/2026/nr-occ-2026-42.html  => nr-occ-2026-42
_NR_RX = re.compile(r"/(nr-occ-\d{4}-\d+|pub-[a-z0-9-]+\d+)\.html?", re.IGNORECASE)


def _occ_external_id(link: str) -> str | None:
    m = _BULLETIN_RX.search(link)
    if m:
        return f"OCC {m.group(1)}"
    m = _NR_RX.search(link)
    if m:
        return m.group(1)
    return None


class OccFeedsWorker(BaseGuidanceWorker):
    source_name = "occ_feeds"
    organization_name = OCC_ORG_NAME
    crawl_delay_s = 5.0
    schedule_minutes = 30

    feeds = OCC_FEEDS

    async def _collect_records(self) -> list[dict[str, Any]]:
        all_records: list[dict[str, Any]] = []
        cutoff = self._bootstrap_cutoff()
        for feed_url, dest, doc_type, category in self.feeds:
            resp = await self.fetch(feed_url)
            if resp is None:
                continue
            try:
                parsed = feedparser.parse(resp.text)
            except Exception:
                logger.exception("%s: feedparser crash for %s", self.source_name, feed_url)
                continue
            for entry in parsed.entries:
                rec = self._entry_to_record(entry, feed_url, dest, doc_type, category, cutoff)
                if rec is not None:
                    all_records.append(rec)
        return all_records

    def _entry_to_record(
        self,
        entry: Any,
        feed_url: str,
        dest: str,
        doc_type: str,
        category: str | None,
        cutoff,
    ) -> dict[str, Any] | None:
        link = (entry.get("link") or "").strip()
        title = (entry.get("title") or "").strip()
        if not link or not title:
            return None

        published_at = parse_rss_event_date(entry)
        if published_at is not None and published_at < cutoff:
            return None

        summary = (entry.get("summary") or entry.get("description") or "").strip() or None
        external_id = _occ_external_id(link)
        source_id = f"occ::{doc_type}::{link}"

        if dest == "press":
            return {
                "source_id": source_id,
                "record_type": "press",
                "org_name": OCC_ORG_NAME,
                "title": title,
                "url": link,
                "summary": summary,
                "published_at": published_at,
                "source": OCC_ORG_NAME,
                "event_type": doc_type,
            }

        return {
            "source_id": source_id,
            "external_id": external_id,
            "record_type": "guidance",
            "org_name": OCC_ORG_NAME,
            "title": title,
            "url": link,
            "summary": summary,
            "category": category,
            "document_type": doc_type,
            "published_at": published_at,
            "publication_date": published_at,
        }
