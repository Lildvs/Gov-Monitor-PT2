"""DOJ Justice Manual title-page worker (Phase B.8 — reduced scope).

Per B.1.1 recon: ``/policies-procedures`` is a dead URL on www.justice.gov;
the only reliably enumerable DOJ guidance surface is the Justice Manual at
``/jm/justice-manual``, which has 10 title-level subpages. JM pages have no
``<time>`` elements, so we track revisions via SHA-256 content-hash diffing.

Behavior:
  - On each poll, fetch all 10 JM title pages (sequentially, honoring DOJ's
    10s crawl-delay shared bucket via ``BaseGuidanceWorker``).
  - Hash the main content area; persist a new ``GuidanceDocument`` row per
    title only when the content hash differs from the most recent stored
    revision for that title.
  - ``source_id`` = ``doj_jm::<slug>::<short-hash>`` so each revision is a
    distinct row and we never overwrite history.
  - ``external_id`` = the JM title slug (e.g. ``jm-title-7-antitrust``).
  - ``publication_date`` = poll time (since JM doesn't expose a real date).
  - ``effective_date`` = ``None``.

Coverage of CRT, AG memos, ATR component pages is deferred to Phase C
(requires component-by-component scraping + JS-rendering work that is
outside the Phase B scope per recon).
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from typing import Any

from bs4 import BeautifulSoup

from app.workers.guidance_base import BaseGuidanceWorker

logger = logging.getLogger(__name__)


DOJ_BASE = "https://www.justice.gov"
DOJ_ORG_NAME = "Department of Justice"
DOJ_HOST_CRAWL_DELAY_S = 10.0

# Confirmed by B.1.1 live probe.
JM_TITLE_PATHS: tuple[tuple[str, str], ...] = (
    ("jm-title-1-organization-and-functions", "JM Title 1 — Organization and Functions"),
    ("title-2-appeals", "JM Title 2 — Appeals"),
    ("title-3-eousa", "JM Title 3 — EOUSA"),
    ("title-4-civil", "JM Title 4 — Civil"),
    ("title-5-enrd", "JM Title 5 — Environment and Natural Resources"),
    ("title-6-tax", "JM Title 6 — Tax"),
    ("title-7-antitrust", "JM Title 7 — Antitrust"),
    ("title-8-civil-rights", "JM Title 8 — Civil Rights"),
    ("title-9-criminal", "JM Title 9 — Criminal"),
    ("justice-manual", "Justice Manual (root index)"),
)

# Selectors for the substantive content area of a JM page (in priority order).
_CONTENT_SELECTORS = (
    "main article",
    "main",
    "div#main-content",
    "div.content",
)


def _extract_main_text(html: str) -> str:
    """Return the main-content text of a JM page, normalized for hashing."""
    soup = BeautifulSoup(html, "html.parser")
    block = None
    for sel in _CONTENT_SELECTORS:
        block = soup.select_one(sel)
        if block is not None:
            break
    if block is None:
        block = soup.body or soup
    text = block.get_text("\n", strip=True)
    # Normalize whitespace so cosmetic edits (re-flow) don't trip the hash.
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _short_hash(full_hash: str) -> str:
    return full_hash[:12]


class DojJmTitlesWorker(BaseGuidanceWorker):
    source_name = "doj_jm_titles"
    organization_name = DOJ_ORG_NAME
    crawl_delay_s = DOJ_HOST_CRAWL_DELAY_S
    # JM revisions are rare (months between substantive edits per recon).
    # Daily polling keeps the 10s DOJ crawl-delay budget at ~100s/day total.
    schedule_minutes = 1440

    titles = JM_TITLE_PATHS

    async def _collect_records(self) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        now = datetime.utcnow()
        for slug, title_label in self.titles:
            url = f"{DOJ_BASE}/jm/{slug}"
            resp = await self.fetch(url)
            if resp is None:
                continue
            try:
                body_text = _extract_main_text(resp.text)
            except Exception:
                logger.exception("%s: text extract failed for %s", self.source_name, url)
                continue
            if not body_text:
                logger.warning("%s: empty body for %s", self.source_name, url)
                continue

            full_hash = _content_hash(body_text)
            short = _short_hash(full_hash)

            # Dedup model: source_id encodes (slug, content-hash). The
            # ``_persist_guidance`` layer skips duplicates by source_id, so
            # unchanged pages naturally produce a no-op insert. New revisions
            # generate a different short-hash and become a new row.
            records.append({
                "source_id": f"doj_jm::{slug}::{short}",
                "external_id": slug,
                "record_type": "guidance",
                "org_name": DOJ_ORG_NAME,
                "title": title_label,
                "url": url,
                "summary": body_text[:500] or None,
                "category": "justice_manual",
                "document_type": "manual_revision",
                "published_at": now,
                "publication_date": now,
            })
        return records
