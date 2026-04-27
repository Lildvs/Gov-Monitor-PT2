"""CISA cybersecurity advisories worker (Phase B.4).

Source: ``https://www.cisa.gov/cybersecurity-advisories/all.xml`` (combined
RSS for advisories, alerts, ICS advisories, ICS alerts, and analysis reports).

Per Q11 (CISA: ``all.xml`` only) and Q15 (empty ``<description>`` => fetch the
linked advisory HTML and extract the first 3 ``<h2>``/``<h3>`` sections as
the summary).

Per the spec, CISA aggressively rate-limits — the recon probe got HTTP 403
within ~1s of the second request. We therefore:
  - run on a 30-min cadence (set in scheduler.py)
  - use the conservative 60s -> 900s exponential backoff baked into
    ``BaseGuidanceWorker``
  - apply a 5s per-host crawl-delay token bucket
"""

from __future__ import annotations

import logging
import re
from typing import Any

import feedparser
from bs4 import BeautifulSoup

from app.dateutils import parse_rss_event_date
from app.workers.guidance_base import BaseGuidanceWorker

logger = logging.getLogger(__name__)


CISA_FEED_URL = "https://www.cisa.gov/cybersecurity-advisories/all.xml"
CISA_ORG_NAME = "Cybersecurity and Infrastructure Security Agency"

# Match the trailing identifier in advisory URLs:
#   /aa26-104a/      => aa26-104a   (Joint advisories)
#   /ar26-007a/      => ar26-007a   (Analysis reports)
#   /al26-088a/      => al26-088a   (Alerts)
#   /icsa-26-001-01/ => icsa-26-001-01  (ICS advisories — uses hyphens)
#   /icsma-26-001-01 => icsma-26-001-01 (ICS medical advisories — hyphens)
_EXTERNAL_ID_RX = re.compile(
    r"/((?:aa|ar|al)\d{2}-\d{3}[a-z]?|(?:icsa|icsma)-\d{2}-\d{3}-\d{2})/?$",
    re.IGNORECASE,
)

_ALERT_TITLE_PREFIX_RX = re.compile(r"^(CISA Issues|CISA Releases? Alert)\b", re.IGNORECASE)


def _classify_document_type(title: str) -> str:
    """Return ``alert`` for alert-shaped titles, else ``advisory``."""
    if _ALERT_TITLE_PREFIX_RX.search(title or ""):
        return "alert"
    return "advisory"


def _summary_from_advisory_html(html: str, *, max_chars: int = 1500) -> str | None:
    """Extract the first 3 ``<h2>``/``<h3>`` sections + their following text.

    Per Q15: when the RSS ``<description>`` is empty, fetch the linked
    advisory page and use the first 3 semantic section headings as the
    summary. We include the heading text plus the immediate following
    paragraph(s) so the summary is informative, not just a heading list.
    """
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    headings = soup.find_all(["h2", "h3"], limit=3)
    if not headings:
        return None
    sections: list[str] = []
    for h in headings:
        title = h.get_text(strip=True)
        if not title:
            continue
        body_parts: list[str] = []
        sib = h.find_next_sibling()
        # Walk forward until the next heading; collect <p> text.
        while sib is not None and sib.name not in {"h2", "h3"}:
            if sib.name in {"p", "ul", "ol", "div"}:
                txt = sib.get_text(" ", strip=True)
                if txt:
                    body_parts.append(txt)
                    if sum(len(b) for b in body_parts) > 400:
                        break
            sib = sib.find_next_sibling()
        joined = " ".join(body_parts).strip()
        if joined:
            sections.append(f"{title} — {joined}")
        else:
            sections.append(title)
    out = "\n\n".join(sections).strip()
    return out[:max_chars] if out else None


class CisaAdvisoriesWorker(BaseGuidanceWorker):
    source_name = "cisa_advisories"
    organization_name = CISA_ORG_NAME
    crawl_delay_s = 5.0
    schedule_minutes = 30

    feed_url: str = CISA_FEED_URL

    async def _collect_records(self) -> list[dict[str, Any]]:
        resp = await self.fetch(self.feed_url)
        if resp is None:
            return []
        return await self._parse_feed_text(resp.text)

    async def _parse_feed_text(self, xml: str) -> list[dict[str, Any]]:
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

            summary = (entry.get("summary") or entry.get("description") or "").strip()
            if not summary:
                summary = await self._summary_fallback(link) or None

            external_id = self._extract_external_id(link, _EXTERNAL_ID_RX)

            records.append({
                "source_id": f"cisa::{link}",
                "external_id": external_id,
                "record_type": "guidance",
                "org_name": CISA_ORG_NAME,
                "title": title,
                "url": link,
                "summary": summary,
                "category": "cybersecurity_advisory",
                "document_type": _classify_document_type(title),
                "published_at": published_at,
                "publication_date": published_at,
            })
        return records

    async def _summary_fallback(self, advisory_url: str) -> str | None:
        """Fetch the advisory HTML and return the first 3 H2/H3 sections."""
        resp = await self.fetch(advisory_url)
        if resp is None:
            return None
        try:
            return _summary_from_advisory_html(resp.text)
        except Exception:
            logger.exception(
                "%s: HTML summary fallback failed for %s",
                self.source_name, advisory_url,
            )
            return None
