"""DOJ press RSS worker (Phase B.7).

Source: ``https://www.justice.gov/news/rss`` (unfiltered DOJ news feed).

Per Q1: routes to ``press_events`` (not ``guidance_documents``).
Per spec §2.4: faceted RSS URLs (e.g. ``/news/rss?f[0]=type:press_release``)
violate DOJ ``robots.txt`` and must NOT be used. We use the unfiltered feed
and rely on link-path classification to drop non-press content (events,
calendar items, etc.) before persistence.

DOJ ``robots.txt`` mandates a 10s crawl-delay. The ``BaseGuidanceWorker``
host-bucket registry shares this single 10s budget across all workers
that target ``www.justice.gov`` (B.7 + B.8 today).
"""

from __future__ import annotations

import logging
import re
from typing import Any

import feedparser

from app.dateutils import parse_rss_event_date
from app.workers.guidance_base import BaseGuidanceWorker

logger = logging.getLogger(__name__)


DOJ_PRESS_FEED_URL = "https://www.justice.gov/news/rss"
DOJ_ORG_NAME = "Department of Justice"
DOJ_HOST_CRAWL_DELAY_S = 10.0

# Path patterns we WANT (press content). Derived from observed DOJ URL slugs:
#   /opa/pr/<slug>            => press release
#   /usao-<state>/pr/<slug>   => U.S. Attorney's Office press release
#   /<component>/pr/<slug>    => component press release
_PRESS_PATH_RX = re.compile(r"/(?:[a-z]+(?:-[a-z]+)*)/pr/", re.IGNORECASE)

# Path patterns we DROP (calendar / events / non-press):
#   /<anything>/event/<slug>
#   /<anything>/blog/<slug>
_DROP_PATH_RX = re.compile(r"/(?:event|blog|calendar)/", re.IGNORECASE)


def _classify_event_type(link: str, title: str) -> str | None:
    """Return ``press_release`` if the link looks like a DOJ press release.

    Returns ``None`` for items that should be dropped (events, etc.).
    """
    if _DROP_PATH_RX.search(link or ""):
        return None
    if _PRESS_PATH_RX.search(link or ""):
        return "press_release"
    # Fall through: ambiguous content. Drop unless title strongly suggests
    # a release.
    if title and re.match(r"(Statement|Remarks|Speech|Testimony)\b", title, re.I):
        return "statement"
    return None


class DojPressWorker(BaseGuidanceWorker):
    source_name = "doj_press"
    organization_name = DOJ_ORG_NAME
    crawl_delay_s = DOJ_HOST_CRAWL_DELAY_S
    schedule_minutes = 30

    feed_url: str = DOJ_PRESS_FEED_URL

    async def _collect_records(self) -> list[dict[str, Any]]:
        resp = await self.fetch(self.feed_url)
        if resp is None:
            return []
        return self._parse_feed_text(resp.text)

    def _parse_feed_text(self, xml: str) -> list[dict[str, Any]]:
        feed = feedparser.parse(xml)
        cutoff = self._bootstrap_cutoff()
        records: list[dict[str, Any]] = []
        for entry in feed.entries:
            link = (entry.get("link") or "").strip()
            title = (entry.get("title") or "").strip()
            if not link or not title:
                continue

            event_type = _classify_event_type(link, title)
            if event_type is None:
                continue

            published_at = parse_rss_event_date(entry)
            if published_at is not None and published_at < cutoff:
                continue

            summary = (entry.get("summary") or entry.get("description") or "").strip() or None

            records.append({
                "source_id": f"doj_press::{link}",
                "record_type": "press",
                "org_name": DOJ_ORG_NAME,
                "title": title,
                "url": link,
                "summary": summary,
                "published_at": published_at,
                "source": DOJ_ORG_NAME,
                "event_type": event_type,
            })
        return records
