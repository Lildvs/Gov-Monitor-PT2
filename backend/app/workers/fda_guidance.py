"""FDA guidance worker (Phase B.12).

The original spec called for a sitemap walk filtered by
``content_type=guidance_document``; recon (B.1.4) showed that path is dead:

  * ``https://www.fda.gov/sitemap.xml`` is an index of 43 sub-sitemaps.
  * The ``content_type`` query parameter is silently ignored by the main
    sitemap and returns an empty ``<urlset/>`` on ``/fda_sitemaps.xml``.

Real list lives at the public search page
``/regulatory-information/search-fda-guidance-documents`` which is rendered
client-side (Drupal Views AJAX). We use the new
:py:meth:`BaseGuidanceWorker.fetch_rendered` (headless Chromium) to snapshot
the populated table, then parse it with BeautifulSoup.

Per FDA's robots.txt the worker enforces a **30-second crawl delay** via the
shared per-host token bucket on ``BaseGuidanceWorker``.

Polling strategy:
  * Each tick walks the first ``MAX_PAGES`` pages of the date-sorted table
    (newest-first by FDA's default sort), 10 rows per page.
  * Records older than the bootstrap cutoff are dropped.
  * For each new (un-seen) record we optionally fetch + extract the first
    page of the linked ``/media/<id>/download`` PDF as a summary blurb.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from typing import Any

from bs4 import BeautifulSoup, Tag

from app.workers.guidance_base import BaseGuidanceWorker

logger = logging.getLogger(__name__)


FDA_BASE = "https://www.fda.gov"
FDA_ORG_NAME = "Food and Drug Administration"

GUIDANCE_LANDING = (
    "https://www.fda.gov/regulatory-information/search-fda-guidance-documents"
)

DEFAULT_MAX_PAGES = 3            # 30 most recent docs per poll tick
DEFAULT_PDF_FETCH_LIMIT = 5      # only pull PDFs for the very freshest items
ROW_SELECTOR = "table tbody tr"

# FDA issue dates render as MM/DD/YYYY in the table.
_DATE_RX = re.compile(r"^\s*(\d{2})/(\d{2})/(\d{4})\s*$")

# Detail-page slug:
#   /regulatory-information/search-fda-guidance-documents/<slug>
_DETAIL_HREF_RX = re.compile(
    r"^/regulatory-information/search-fda-guidance-documents/([^/?#]+)/?$",
)

# Direct PDF in the "Document" column:
#   /media/<numeric-id>/download
_PDF_HREF_RX = re.compile(r"^/media/(\d+)/download/?$")


def _absolutize(href: str) -> str:
    if not href:
        return ""
    if href.startswith("http"):
        return href
    if href.startswith("/"):
        return f"{FDA_BASE}{href}"
    return f"{FDA_BASE}/{href}"


def _parse_us_date(text: str) -> datetime | None:
    m = _DATE_RX.match(text or "")
    if not m:
        return None
    mm, dd, yyyy = m.groups()
    try:
        return datetime(int(yyyy), int(mm), int(dd))
    except ValueError:
        return None


def _classify_document_type(status: str, topic: str) -> str:
    """Map FDA's status column to our internal ``document_type`` taxonomy."""
    s = (status or "").strip().lower()
    if s == "draft":
        return "guidance_draft"
    if s == "final":
        return "guidance_final"
    if s == "withdrawn":
        return "guidance_withdrawn"
    return "guidance"


def parse_guidance_table(html: str) -> list[dict[str, Any]]:
    """Parse a *single* rendered guidance-search page into normalized records.

    The 9 columns observed in production are:
      0 Summary (title + detail link)
      1 Document (PDF link)
      2 Issue Date (MM/DD/YYYY)
      3 FDA Organization
      4 Topic
      5 Guidance Status
      6 Open for Comment (Yes/No)
      7 Comment Closing Date on Draft
      8 Docket Number (links to regulations.gov)
    """
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select(ROW_SELECTOR)
    out: list[dict[str, Any]] = []
    for row in rows:
        cells = row.select("td")
        if len(cells) < 6:
            # Page returned fewer columns than expected; skip rather than
            # raise so a layout change doesn't crash the whole poll.
            continue
        title_cell = cells[0]
        pdf_cell = cells[1]
        date_cell = cells[2]
        org_cell = cells[3]
        topic_cell = cells[4]
        status_cell = cells[5]
        comment_open_cell = cells[6] if len(cells) > 6 else None
        docket_cell = cells[8] if len(cells) > 8 else None

        title_link: Tag | None = title_cell.select_one("a[href]")
        if title_link is None:
            continue
        title = title_link.get_text(" ", strip=True)
        detail_href = title_link.get("href", "")
        detail_url = _absolutize(detail_href)

        # Detail slug is the most stable per-document identifier FDA exposes.
        slug_match = _DETAIL_HREF_RX.match(detail_href)
        slug = slug_match.group(1) if slug_match else None

        pdf_link = pdf_cell.select_one("a[href]")
        pdf_href = pdf_link.get("href", "") if pdf_link else ""
        pdf_match = _PDF_HREF_RX.match(pdf_href)
        media_id = pdf_match.group(1) if pdf_match else None
        pdf_url = _absolutize(pdf_href) if pdf_href else None

        published_at = _parse_us_date(date_cell.get_text(" ", strip=True))
        org_subunit = org_cell.get_text(" ", strip=True) or None
        topic = topic_cell.get_text(" ", strip=True) or None
        status = status_cell.get_text(" ", strip=True) or None
        comment_open = (
            (comment_open_cell.get_text(" ", strip=True) or "").lower() == "yes"
            if comment_open_cell is not None else False
        )
        docket = docket_cell.get_text(" ", strip=True) if docket_cell else None

        # Stable source_id: prefer slug (from detail URL); fall back to
        # media_id (PDF id); fall back to docket+title hash if neither exist.
        # We never want a row to silently collapse with another distinct row.
        source_key = slug or (f"media-{media_id}" if media_id else None)
        if not source_key:
            # Last-resort key derived from title; acceptable because the
            # docket-only rows are rare and the title is human-curated.
            source_key = re.sub(r"\W+", "-", title.lower()).strip("-")[:80]

        if not title or not source_key:
            continue

        record: dict[str, Any] = {
            "source_id": f"fda_guidance::{source_key}",
            "external_id": docket or media_id or slug,
            "record_type": "guidance",
            "org_name": FDA_ORG_NAME,
            "title": title,
            "url": detail_url or GUIDANCE_LANDING,
            "summary": None,
            "category": "guidance_document",
            "document_type": _classify_document_type(status or "", topic or ""),
            "published_at": published_at,
            "publication_date": published_at,
            # Auxiliary fields kept on the dict for downstream extension
            # (not currently persisted but available to future migrations):
            "_pdf_url": pdf_url,
            "_org_subunit": org_subunit,
            "_topic": topic,
            "_status": status,
            "_comment_open": comment_open,
            "_docket": docket,
        }
        out.append(record)
    return out


class FdaGuidanceWorker(BaseGuidanceWorker):
    """Poll the FDA guidance search page (rendered) and persist new entries."""

    source_name = "fda_guidance"
    organization_name = FDA_ORG_NAME
    # FDA robots.txt advertises Crawl-delay: 30 for default user agents.
    # Token bucket is shared per-host so simultaneous FDA workers respect this.
    crawl_delay_s = 30.0
    schedule_minutes = 360  # every 6h — stays comfortably within crawl budget
    # FDA's table fully populates after Drupal's Views AJAX call returns;
    # ``networkidle`` is too strict (FDA loads telemetry pings continuously),
    # so we use ``domcontentloaded`` + an explicit selector wait below.
    render_wait_until = "domcontentloaded"
    render_timeout_ms = 45_000

    landing_url: str = GUIDANCE_LANDING
    max_pages: int = DEFAULT_MAX_PAGES
    pdf_fetch_limit: int = DEFAULT_PDF_FETCH_LIMIT

    def _page_url(self, page: int) -> str:
        # Drupal pager: page=0 is the implicit first page (also reachable
        # without the parameter); page=1 is the second, etc.
        if page <= 0:
            return self.landing_url
        return f"{self.landing_url}?page={page}"

    async def _collect_records(self) -> list[dict[str, Any]]:
        cutoff = self._bootstrap_cutoff()
        all_records: list[dict[str, Any]] = []
        seen_keys: set[str] = set()

        for page_idx in range(self.max_pages):
            page_url = self._page_url(page_idx)
            page_records: list[dict[str, Any]] = []
            # FDA's Drupal Views table is occasionally hydrated *after*
            # ``wait_for_selector`` first matches (the selector can match
            # an empty placeholder ``<tr>`` injected by the framework).
            # Re-fetch once if the first parse comes up empty, before
            # concluding the page actually has no data.
            for attempt in (1, 2):
                html = await self.fetch_rendered(
                    page_url,
                    wait_for_selector=ROW_SELECTOR,
                )
                if not html:
                    logger.warning(
                        "%s: rendered fetch returned no HTML for page %d (attempt %d)",
                        self.source_name, page_idx, attempt,
                    )
                    break
                try:
                    page_records = parse_guidance_table(html)
                except Exception:
                    logger.exception(
                        "%s: parse failed on page %d (attempt %d)",
                        self.source_name, page_idx, attempt,
                    )
                    page_records = []
                    break
                if page_records:
                    break
                # Empty parse on a known-populated page → likely the
                # placeholder-row race; back off briefly and retry.
                logger.info(
                    "%s: page %d returned no rows on attempt %d; retrying",
                    self.source_name, page_idx, attempt,
                )
                await asyncio.sleep(2.0)

            if not page_records:
                logger.info(
                    "%s: no rows on page %d after retries; stopping pagination",
                    self.source_name, page_idx,
                )
                break

            stop_paging = False
            for rec in page_records:
                # In-poll dedup (rare overlap if FDA inserts a row between
                # page-1 and page-2 fetches and shifts the offset).
                key = rec["source_id"]
                if key in seen_keys:
                    continue
                seen_keys.add(key)

                pa = rec.get("published_at")
                if pa is not None and pa < cutoff:
                    # Rows are date-sorted desc; once we cross cutoff on a
                    # given page we can stop pagination entirely.
                    stop_paging = True
                    continue
                all_records.append(rec)

            if stop_paging:
                break

        # Optional PDF text extraction for the freshest N items only — keeps
        # crawl-delay budget under control (each PDF is one extra GET at 30s
        # per request).
        if self.pdf_fetch_limit > 0:
            for rec in all_records[: self.pdf_fetch_limit]:
                pdf_url = rec.get("_pdf_url")
                if not pdf_url:
                    continue
                try:
                    text = await self._extract_pdf_text(pdf_url)
                except Exception:
                    logger.exception(
                        "%s: PDF extract failed for %s",
                        self.source_name, pdf_url,
                    )
                    text = None
                if text:
                    rec["summary"] = text

        return all_records
