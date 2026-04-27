"""IRS Internal Revenue Bulletin worker (Phase B.10).

Two-stage:

1. **Stage 1 (every poll)**: Fetch ``https://www.irs.gov/irb`` and parse the
   IRB issue table. Yields IRB issue URLs of the form
   ``https://www.irs.gov/irb/<YYYY>-<NN>_IRB``.

2. **Stage 2 (only for new IRBs)**: For each IRB issue not previously seen
   (checked via ``source_id`` prefix lookup), fetch the issue page and
   extract every per-item ``<h2>`` heading matching one of the 6 sub-doc-types
   (per Q3): Rev. Rul., Rev. Proc., Notice, Treasury Decision, Announcement,
   Proposed Reg.

Coverage scope: 2024-onward. Older IRB DOM is fragile and is deferred to
Phase C if needed.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from bs4 import BeautifulSoup, Tag

from app.workers.guidance_base import BaseGuidanceWorker

logger = logging.getLogger(__name__)


IRS_IRB_INDEX_URL = "https://www.irs.gov/irb"
IRS_ORG_NAME = "Internal Revenue Service"

# IRB issue link pattern, e.g. /irb/2026-17_IRB
_ISSUE_HREF_RX = re.compile(r"/irb/(\d{4})-(\d+)_IRB(?:[/?#]|$)", re.IGNORECASE)

# h2 heading pattern, e.g. "Notice 2026-24, page 835.".
#
# IMPORTANT: the second capture MUST start with a digit. The previous
# pattern ``[\dA-Z][\d\-A-Z]*`` combined with ``re.IGNORECASE`` matched
# generic words such as "of" or "Proposed" — so headings like
# "Notice of Proposed Rulemaking" produced spurious external_ids
# ("Notice of") that collided across issues. Real IRS identifiers are
# always one of:
#   * ``YYYY-N+``                   (Rev. Rul./Proc., Notice, Announcement)
#   * bare ``DDDD+`` four-or-more-digit  (T.D. / Treasury Decision)
#   * REG number captured by the prefix group itself (the "REG-" alt)
_ITEM_HEADING_RX = re.compile(
    r"^(Rev\.?\s*Rul\.?|Rev\.?\s*Proc\.?|Notice|Announcement|T\.D\.|"
    r"Treasury Decision|Proposed Reg|REG-)\s*(\d[\d\-]*)",
    re.IGNORECASE,
)

# Map raw heading prefix -> normalized document_type for the schema.
_TYPE_NORMALIZE: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"^Rev\.?\s*Rul", re.I), "revenue_ruling", "Rev. Rul."),
    (re.compile(r"^Rev\.?\s*Proc", re.I), "revenue_procedure", "Rev. Proc."),
    (re.compile(r"^T\.D\.|^Treasury Decision", re.I), "treasury_decision", "T.D."),
    (re.compile(r"^Notice", re.I), "notice", "Notice"),
    (re.compile(r"^Announcement", re.I), "announcement", "Announcement"),
    (re.compile(r"^Proposed Reg|^REG-", re.I), "proposed_regulation", "Proposed Reg"),
)

# Year cutoff per spec (only IRBs from 2024 onward).
MIN_YEAR = 2024


def _normalize_doc_type(raw: str) -> tuple[str, str] | None:
    for rx, dtype, label in _TYPE_NORMALIZE:
        if rx.search(raw):
            return dtype, label
    return None


def _parse_issue_index(html: str) -> list[tuple[int, int, str]]:
    """Parse /irb landing page; return list of (year, issue_no, url)."""
    soup = BeautifulSoup(html, "html.parser")
    seen: set[tuple[int, int]] = set()
    out: list[tuple[int, int, str]] = []
    for a in soup.select("a[href*='/irb/']"):
        href = a.get("href", "")
        m = _ISSUE_HREF_RX.search(href)
        if not m:
            continue
        year, issue = int(m.group(1)), int(m.group(2))
        if year < MIN_YEAR:
            continue
        if (year, issue) in seen:
            continue
        seen.add((year, issue))
        url = href if href.startswith("http") else f"https://www.irs.gov{href}"
        out.append((year, issue, url))
    return out


def _parse_irb_items(
    issue_html: str, year: int, issue_no: int, issue_url: str,
) -> list[dict[str, Any]]:
    """Extract per-item records from a single IRB issue page."""
    soup = BeautifulSoup(issue_html, "html.parser")
    seen_ids: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for h2 in soup.find_all("h2"):
        title_text = h2.get_text(strip=True)
        m = _ITEM_HEADING_RX.match(title_text)
        if not m:
            continue
        norm = _normalize_doc_type(m.group(1))
        if norm is None:
            continue
        dtype, label = norm
        item_id = m.group(2)
        # Dedup: each item appears twice (TOC + body); keep the first.
        if (dtype, item_id) in seen_ids:
            continue
        seen_ids.add((dtype, item_id))

        # Capture body summary (first paragraph following the heading,
        # up to ~500 chars, stopping at the next h2).
        body_parts: list[str] = []
        sib = h2.find_next_sibling()
        while sib is not None and getattr(sib, "name", None) != "h2":
            if isinstance(sib, Tag) and sib.name in {"p", "div"}:
                txt = sib.get_text(" ", strip=True)
                if txt:
                    body_parts.append(txt)
                    if sum(len(b) for b in body_parts) > 500:
                        break
            sib = sib.find_next_sibling()
        summary = " ".join(body_parts).strip()[:500] or None

        external_id = f"{label} {item_id}"
        out.append({
            "source_id": f"irs::{year}-{issue_no:02d}::{dtype}::{item_id}",
            "external_id": external_id,
            "record_type": "guidance",
            "org_name": IRS_ORG_NAME,
            "title": f"{external_id} (IRB {year}-{issue_no})",
            "url": issue_url,
            "summary": summary,
            "category": "internal_revenue_bulletin",
            "document_type": dtype,
            # IRS does not surface a per-item publication date in the index;
            # use the IRB issue boundary as the best available proxy
            # (see B.10 doc — older IRB pages don't expose one either).
            "published_at": None,
            "publication_date": None,
        })
    return out


class IrsIrbWorker(BaseGuidanceWorker):
    source_name = "irs_irb"
    organization_name = IRS_ORG_NAME
    crawl_delay_s = 5.0
    # IRBs publish weekly. Every 6h is more than enough; the
    # `_has_any_with_prefix` guard makes most polls cheap (no drill-down).
    schedule_minutes = 360

    index_url: str = IRS_IRB_INDEX_URL
    min_year: int = MIN_YEAR

    async def _collect_records(self) -> list[dict[str, Any]]:
        # Stage 1: index
        resp = await self.fetch(self.index_url)
        if resp is None:
            return []
        issues = _parse_issue_index(resp.text)
        if not issues:
            logger.warning("%s: no IRB issues parsed from %s", self.source_name, self.index_url)
            return []

        cutoff_year = max(self.min_year, datetime.utcnow().year - 1)
        recent = [(y, i, u) for (y, i, u) in issues if y >= cutoff_year]

        all_records: list[dict[str, Any]] = []
        for year, issue_no, url in recent:
            prefix = f"irs::{year}-{issue_no:02d}::"
            if await self._has_any_with_prefix(prefix):
                # Already drilled down; skip stage 2 for this issue.
                continue
            issue_resp = await self.fetch(url)
            if issue_resp is None:
                continue
            try:
                items = _parse_irb_items(issue_resp.text, year, issue_no, url)
            except Exception:
                logger.exception("%s: parse failed for %s", self.source_name, url)
                continue
            all_records.extend(items)
        return all_records
