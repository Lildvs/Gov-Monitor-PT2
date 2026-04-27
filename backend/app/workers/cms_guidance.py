"""CMS guidance worker (Phase B.11).

Two sources, single worker:

1. **CMS QSO policy memos** — child page
   ``/medicare/health-safety-standards/quality-safety-oversight-general-information/policy-memos/policy-memos-states-cms-locations``
   (~700 server-rendered table rows; columns: Title | Memo # | Posting Date | FY).

2. **CMS Transmittals** — annual page
   ``/medicare/regulations-guidance/transmittals/<YYYY>-transmittals``
   (10+ rows per year; columns include Pub #, Issue Date, Subject,
   Implementation Date, CR #, etc.). The year is computed at poll time and
   rolls over automatically every January 1.

Per Q13: a Phase C extension may add prior years; for Phase B we only
collect the current calendar year's transmittals.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from bs4 import BeautifulSoup, Tag

from app.dateutils import parse_iso_event_date
from app.workers.guidance_base import BaseGuidanceWorker

logger = logging.getLogger(__name__)


CMS_BASE = "https://www.cms.gov"
CMS_ORG_NAME = "Centers for Medicare and Medicaid Services"

QSO_MEMO_URL = (
    "https://www.cms.gov/medicare/health-safety-standards/"
    "quality-safety-oversight-general-information/policy-memos/"
    "policy-memos-states-cms-locations"
)


def transmittal_url_for_year(year: int) -> str:
    return (
        f"https://www.cms.gov/medicare/regulations-guidance/"
        f"transmittals/{year}-transmittals"
    )


# Strip Drupal cell labels: "Title XXX", "Memo # XXX", "Posting Date YYYY-MM-DD".
_LABEL_PREFIX_RX = re.compile(r"^(Title|Memo\s*#|Posting Date|Fiscal Year)\s+", re.I)


def _clean_cell(text: str) -> str:
    s = (text or "").strip()
    return _LABEL_PREFIX_RX.sub("", s).strip()


def _absolutize(href: str) -> str:
    if not href:
        return ""
    if href.startswith("http"):
        return href
    if href.startswith("/"):
        return f"{CMS_BASE}{href}"
    return f"{CMS_BASE}/{href}"


def _parse_qso_table(html: str) -> list[dict[str, Any]]:
    """Parse a QSO memos table; return one normalized record per row."""
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select("table tbody tr")
    out: list[dict[str, Any]] = []
    for row in rows:
        cells = row.select("td")
        if len(cells) < 3:
            continue
        title_cell = cells[0]
        memo_cell = cells[1]
        date_cell = cells[2]

        link = title_cell.select_one("a[href]")
        title = _clean_cell(title_cell.get_text(" ", strip=True))
        href = link.get("href", "") if link else ""
        url = _absolutize(href)
        memo_id = _clean_cell(memo_cell.get_text(" ", strip=True))
        date_str = _clean_cell(date_cell.get_text(" ", strip=True))
        published_at = parse_iso_event_date(date_str)

        if not title or not memo_id:
            continue

        out.append({
            "source_id": f"cms_qso::{memo_id}",
            "external_id": memo_id,
            "record_type": "guidance",
            "org_name": CMS_ORG_NAME,
            "title": title,
            "url": url or QSO_MEMO_URL,
            "summary": None,
            "category": "qso_policy_memo",
            "document_type": "qso_memo",
            "published_at": published_at,
            "publication_date": published_at,
        })
    return out


def _parse_transmittals_table(html: str, year: int) -> list[dict[str, Any]]:
    """Parse one year's transmittals table."""
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select("table tbody tr")
    out: list[dict[str, Any]] = []
    for row in rows:
        cells = row.select("td")
        if len(cells) < 3:
            continue
        pub_cell = cells[0]
        date_cell = cells[1]
        subject_cell = cells[2]
        impl_cell = cells[3] if len(cells) > 3 else None

        link = pub_cell.select_one("a[href]")
        pub_id = pub_cell.get_text(" ", strip=True)
        href = link.get("href", "") if link else ""
        url = _absolutize(href)
        date_str = date_cell.get_text(" ", strip=True)
        published_at = parse_iso_event_date(date_str)
        subject = subject_cell.get_text(" ", strip=True)
        effective = (
            parse_iso_event_date(impl_cell.get_text(" ", strip=True))
            if impl_cell is not None else None
        )

        if not pub_id or not subject:
            continue

        out.append({
            "source_id": f"cms_transmittal::{pub_id}",
            "external_id": pub_id,
            "record_type": "guidance",
            "org_name": CMS_ORG_NAME,
            "title": subject,
            "url": url or transmittal_url_for_year(year),
            "summary": None,
            "category": "transmittal",
            "document_type": "transmittal",
            "published_at": published_at,
            "publication_date": published_at,
            "effective_date": effective,
        })
    return out


class CmsGuidanceWorker(BaseGuidanceWorker):
    source_name = "cms_guidance"
    organization_name = CMS_ORG_NAME
    crawl_delay_s = 2.0
    schedule_minutes = 60

    qso_url: str = QSO_MEMO_URL

    async def _collect_records(self) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        cutoff = self._bootstrap_cutoff()

        # ---- QSO memos ---------------------------------------------------
        qso_resp = await self.fetch(self.qso_url)
        if qso_resp is not None:
            try:
                qso_records = _parse_qso_table(qso_resp.text)
            except Exception:
                logger.exception("%s: QSO parse failed", self.source_name)
                qso_records = []
            for r in qso_records:
                pa = r.get("published_at")
                if pa is not None and pa < cutoff:
                    continue
                records.append(r)

        # ---- Transmittals (current year, automatic rollover) -------------
        current_year = datetime.utcnow().year
        t_url = transmittal_url_for_year(current_year)
        t_resp = await self.fetch(t_url)
        if t_resp is not None:
            try:
                t_records = _parse_transmittals_table(t_resp.text, current_year)
            except Exception:
                logger.exception("%s: transmittals parse failed", self.source_name)
                t_records = []
            for r in t_records:
                pa = r.get("published_at")
                if pa is not None and pa < cutoff:
                    continue
                records.append(r)

        return records
