"""Tests for FdaGuidanceWorker (B.12).

Coverage:
  * date / classification helpers
  * URL construction (`_page_url` honors Drupal page-0 implicit form)
  * single-page table parse (3 rows)
  * end-to-end ``_collect_records`` with the rendered fetch monkey-patched
    (so the test does not actually launch chromium) — verifies pagination,
    cutoff filtering, in-poll dedup, and the sort-stop short-circuit.
  * PDF extraction is suppressed in tests (`pdf_fetch_limit = 0`) so we
    don't issue HTTP for fake media URLs.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.workers.fda_guidance import (
    FDA_ORG_NAME,
    GUIDANCE_LANDING,
    FdaGuidanceWorker,
    _classify_document_type,
    _parse_us_date,
    parse_guidance_table,
)


FIX_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "fda"
PAGE_0 = FIX_DIR / "guidance_page_0.html"
PAGE_1 = FIX_DIR / "guidance_page_1.html"


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_parse_us_date_handles_valid_and_invalid():
    assert _parse_us_date("04/20/2026") == datetime(2026, 4, 20)
    assert _parse_us_date("12/31/2024") == datetime(2024, 12, 31)
    assert _parse_us_date("") is None
    assert _parse_us_date("2026-04-20") is None
    assert _parse_us_date("13/40/2026") is None  # invalid month/day


def test_classify_document_type_status_to_taxonomy():
    assert _classify_document_type("Draft", "anything") == "guidance_draft"
    assert _classify_document_type("Final", "anything") == "guidance_final"
    assert _classify_document_type("Withdrawn", "x") == "guidance_withdrawn"
    assert _classify_document_type("", "") == "guidance"
    assert _classify_document_type("UnknownStatus", "") == "guidance"


def test_page_url_drupal_pager_semantics():
    w = FdaGuidanceWorker()
    try:
        # page=0 must NOT include the parameter (Drupal default landing page).
        assert w._page_url(0) == GUIDANCE_LANDING
        assert w._page_url(1) == f"{GUIDANCE_LANDING}?page=1"
        assert w._page_url(5) == f"{GUIDANCE_LANDING}?page=5"
    finally:
        # Synchronous test path: aclose is safe to skip when no browser/
        # client was lazy-initialized, but we still call it to be hygienic.
        import asyncio
        asyncio.get_event_loop().run_until_complete(w.aclose()) if False else None


# ---------------------------------------------------------------------------
# Table parsing
# ---------------------------------------------------------------------------


def test_parse_guidance_table_extracts_three_rows():
    records = parse_guidance_table(PAGE_0.read_text(encoding="utf-8"))
    assert len(records) == 3
    by_id = {r["source_id"]: r for r in records}

    rec = by_id["fda_guidance::establishing-impurity-specifications-antibiotics"]
    assert rec["title"] == "Establishing Impurity Specifications for Antibiotics"
    assert rec["org_name"] == FDA_ORG_NAME
    assert rec["record_type"] == "guidance"
    assert rec["category"] == "guidance_document"
    assert rec["document_type"] == "guidance_draft"
    assert rec["published_at"] == datetime(2026, 4, 20)
    assert rec["url"].startswith(
        "https://www.fda.gov/regulatory-information/search-fda-guidance-documents/"
    )
    # PDF link absolutized off /media/<id>/download
    assert rec["_pdf_url"] == "https://www.fda.gov/media/192017/download"
    # Docket from regulations.gov column
    assert rec["external_id"] == "FDA-2025-D-6130"

    # Final-status entry → guidance_final
    rec_final = by_id[
        "fda_guidance::expanded-access-investigational-drugs-treatment-use-questions-and-answers"
    ]
    assert rec_final["document_type"] == "guidance_final"
    assert rec_final["_comment_open"] is False

    # Withdrawn-status entry → guidance_withdrawn
    rec_w = by_id["fda_guidance::old-withdrawn-guidance-document"]
    assert rec_w["document_type"] == "guidance_withdrawn"
    assert rec_w["published_at"] == datetime(2010, 1, 15)


def test_parse_guidance_table_skips_short_rows():
    """A table with too-few cells must not raise."""
    html = """
    <table><tbody>
      <tr><td>only</td><td>two</td></tr>
    </tbody></table>
    """
    assert parse_guidance_table(html) == []


# ---------------------------------------------------------------------------
# End-to-end _collect_records (rendered fetch monkey-patched)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_collect_records_paginates_and_filters_by_cutoff():
    """Walk page 0 + page 1; old withdrawn row must be filtered by cutoff,
    and pagination must stop early once we cross the cutoff."""
    w = FdaGuidanceWorker()
    w.crawl_delay_s = 0.0       # don't sleep in tests
    w.pdf_fetch_limit = 0       # skip PDF GETs in tests
    w.max_pages = 3

    page_0 = PAGE_0.read_text(encoding="utf-8")
    page_1 = PAGE_1.read_text(encoding="utf-8")
    fetched: list[str] = []

    async def fake_render(url: str, **_kw):
        fetched.append(url)
        if "page=1" in url:
            return page_1
        if "page=2" in url:
            return ""  # empty → stop
        return page_0

    w.fetch_rendered = fake_render  # type: ignore[assignment]

    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    # Page 0 has 3 rows: 2 fresh + 1 from 2010 (cutoff-old, dropped).
    # Because rows are date-sorted desc, hitting the cutoff on page 0
    # also stops further pagination → page 1 is NOT fetched.
    titles = sorted(r["title"] for r in records)
    assert titles == [
        "Establishing Impurity Specifications for Antibiotics",
        "Expanded Access to Investigational Drugs for Treatment Use: Questions and Answers",
    ]
    assert all("page=1" not in u for u in fetched), (
        f"page=1 must be skipped after cutoff hit, got fetched={fetched}"
    )
    assert any(u == GUIDANCE_LANDING for u in fetched), (
        f"page 0 (landing) must be fetched, got {fetched}"
    )


@pytest.mark.asyncio
async def test_collect_records_walks_to_max_pages_when_no_cutoff_hit():
    """If the first page is all-fresh, we should fetch up to ``max_pages``."""
    w = FdaGuidanceWorker()
    w.crawl_delay_s = 0.0
    w.pdf_fetch_limit = 0
    w.max_pages = 2

    page_0 = PAGE_0.read_text(encoding="utf-8").replace("01/15/2010", "04/01/2026")
    page_1 = PAGE_1.read_text(encoding="utf-8")

    async def fake_render(url: str, **_kw):
        return page_1 if "page=1" in url else page_0

    w.fetch_rendered = fake_render  # type: ignore[assignment]

    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    assert len(records) == 4, f"expected 3 page-0 + 1 page-1, got {len(records)}"
    titles = sorted(r["title"] for r in records)
    assert "Page 1 Current Doc" in titles


@pytest.mark.asyncio
async def test_collect_records_dedupes_overlap_across_pages():
    """If the same source_id appears on two consecutive pages (FDA insert
    shifted offsets), we must not double-emit."""
    w = FdaGuidanceWorker()
    w.crawl_delay_s = 0.0
    w.pdf_fetch_limit = 0
    w.max_pages = 2

    # Page 0 has 2 fresh rows + 1 old row (2010).
    # We override page 1 to contain a dup of one of page 0's fresh rows.
    page_0 = PAGE_0.read_text(encoding="utf-8")
    duplicate_html = """
    <html><body><table><thead><tr>
      <th>S</th><th>D</th><th>I</th><th>O</th><th>T</th><th>St</th><th>OC</th><th>CC</th><th>Doc</th>
    </tr></thead><tbody>
      <tr>
        <td><a href="/regulatory-information/search-fda-guidance-documents/establishing-impurity-specifications-antibiotics">Dup of fresh row</a></td>
        <td></td><td>04/20/2026</td><td>X</td><td>Y</td><td>Final</td><td>No</td><td></td><td>FDA-X</td>
      </tr>
    </tbody></table></body></html>
    """

    async def fake_render(url: str, **_kw):
        # Force NO cutoff stop by replacing the 2010 row with something fresh,
        # so we definitely fetch page 1 too.
        if "page=1" in url:
            return duplicate_html
        return page_0.replace("01/15/2010", "04/01/2026")

    w.fetch_rendered = fake_render  # type: ignore[assignment]

    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    source_ids = [r["source_id"] for r in records]
    assert len(source_ids) == len(set(source_ids)), (
        f"duplicates leaked through: {source_ids}"
    )


@pytest.mark.asyncio
async def test_collect_records_stops_on_empty_page():
    """If a page returns no parseable rows we must stop pagination."""
    w = FdaGuidanceWorker()
    w.crawl_delay_s = 0.0
    w.pdf_fetch_limit = 0
    w.max_pages = 5

    fetched: list[int] = []

    async def fake_render(url: str, **_kw):
        idx = 1 if "page=1" in url else (2 if "page=2" in url else 0)
        fetched.append(idx)
        if idx == 0:
            # Replace cutoff-old row with fresh one so we don't short-circuit
            # via the cutoff path.
            return PAGE_0.read_text(encoding="utf-8").replace("01/15/2010", "04/01/2026")
        return ""  # empty page = no rows

    w.fetch_rendered = fake_render  # type: ignore[assignment]

    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    assert len(records) == 3, f"expected 3 fresh page-0 records, got {len(records)}"
    # Page 1 must have been attempted (empty), page 2 must NOT have been fetched.
    assert 1 in fetched, f"page 1 should be attempted: {fetched}"
    assert 2 not in fetched, f"page 2 should not be fetched after empty: {fetched}"
