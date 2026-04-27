"""OSHA Letters of Interpretation worker (Phase B.5).

Source: ``https://www.osha.gov/laws-regs/standardinterpretations.xml`` (RSS).

Per spec: 5-entry rolling window (OSHA only ships the most recent 5 in the
feed). Historical backfill is explicitly deferred. ``document_type`` is set
to ``letter_of_interpretation`` for every record.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import feedparser

from app.dateutils import parse_rss_event_date
from app.workers.guidance_base import BaseGuidanceWorker

logger = logging.getLogger(__name__)


OSHA_FEED_URL = "https://www.osha.gov/laws-regs/standardinterpretations.xml"
OSHA_ORG_NAME = "Occupational Safety and Health Administration"

# OSHA LOI URLs typically end in a date-shaped slug, e.g.:
#   /laws-regs/standardinterpretations/2026-04-08
#   /laws-regs/standardinterpretations/2026-04-08-0
_EXTERNAL_ID_RX = re.compile(r"/standardinterpretations/(\d{4}-\d{2}-\d{2}(?:-\d+)?)/?$")


class OshaLoiWorker(BaseGuidanceWorker):
    source_name = "osha_loi"
    organization_name = OSHA_ORG_NAME
    crawl_delay_s = 2.0
    # OSHA RSS only exposes a rolling 5-entry window; per-hour polling
    # captures everything new without burdening the host.
    schedule_minutes = 60

    feed_url: str = OSHA_FEED_URL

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

            published_at = parse_rss_event_date(entry)
            if published_at is not None and published_at < cutoff:
                continue

            summary = (entry.get("summary") or entry.get("description") or "").strip() or None
            external_id = self._extract_external_id(link, _EXTERNAL_ID_RX)

            records.append({
                "source_id": f"osha_loi::{link}",
                "external_id": external_id,
                "record_type": "guidance",
                "org_name": OSHA_ORG_NAME,
                "title": title,
                "url": link,
                "summary": summary,
                "category": "letter_of_interpretation",
                "document_type": "letter_of_interpretation",
                "published_at": published_at,
                "publication_date": published_at,
            })
        return records
