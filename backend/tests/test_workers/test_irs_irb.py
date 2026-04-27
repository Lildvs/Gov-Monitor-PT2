"""Tests for IrsIrbWorker (B.10)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workers.irs_irb import (
    IRS_IRB_INDEX_URL,
    IRS_ORG_NAME,
    IrsIrbWorker,
    _normalize_doc_type,
    _parse_irb_items,
    _parse_issue_index,
)


FIX_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "irs"
IDX = FIX_DIR / "irb_index.html"
IRB17 = FIX_DIR / "irb_2026_17.html"


def test_normalize_doc_type_all_six():
    assert _normalize_doc_type("Rev. Rul.") == ("revenue_ruling", "Rev. Rul.")
    assert _normalize_doc_type("Rev. Proc.") == ("revenue_procedure", "Rev. Proc.")
    assert _normalize_doc_type("Notice") == ("notice", "Notice")
    assert _normalize_doc_type("T.D.") == ("treasury_decision", "T.D.")
    assert _normalize_doc_type("Treasury Decision") == ("treasury_decision", "T.D.")
    assert _normalize_doc_type("Announcement") == ("announcement", "Announcement")
    assert _normalize_doc_type("REG-103456-25") == ("proposed_regulation", "Proposed Reg")
    assert _normalize_doc_type("Proposed Reg") == ("proposed_regulation", "Proposed Reg")


def test_normalize_doc_type_unknown():
    assert _normalize_doc_type("Random text") is None


def test_parse_irb_items_rejects_prose_headings():
    """Regression for the IRB external_id collision bug.

    Headings like "Notice of Proposed Rulemaking" or "Announcement of
    Disciplinary Sanctions" used to slip through the item heading regex
    because ``[\\dA-Z]`` combined with ``re.IGNORECASE`` matched plain
    letters, yielding spurious external_ids ("Notice of",
    "Announcement of"). They MUST now be ignored — only true IRS item
    identifiers (digit-leading) should produce records.
    """
    fake_html = """
    <html><body>
      <h2>Notice of Proposed Rulemaking</h2>
      <p>Some prose here.</p>
      <h2>Announcement of Disciplinary Sanctions</h2>
      <p>More prose.</p>
      <h2>Notice 2026-99, page 9</h2>
      <p>Real notice body.</p>
      <h2>Proposed Reg of clarifications</h2>
      <p>Should not match either.</p>
    </body></html>
    """
    items = _parse_irb_items(
        fake_html, 2026, 99, "https://www.irs.gov/irb/2026-99_IRB",
    )
    assert len(items) == 1
    assert items[0]["external_id"] == "Notice 2026-99"
    assert items[0]["source_id"] == "irs::2026-99::notice::2026-99"


def test_parse_issue_index_filters_by_min_year():
    issues = _parse_issue_index(IDX.read_text(encoding="utf-8"))
    years = {y for (y, _i, _u) in issues}
    # 2023 must be filtered (MIN_YEAR=2024)
    assert 2023 not in years
    assert 2026 in years
    assert 2025 in years
    # 3 valid issues
    assert len(issues) == 3
    # URLs are absolutized
    for _y, _i, u in issues:
        assert u.startswith("https://www.irs.gov/irb/")


def test_parse_irb_items_extracts_all_six_types_and_dedupes():
    items = _parse_irb_items(
        IRB17.read_text(encoding="utf-8"),
        2026, 17, "https://www.irs.gov/irb/2026-17_IRB",
    )
    types = {it["document_type"] for it in items}
    # All 6 sub-doc-types present
    assert types == {
        "revenue_ruling", "revenue_procedure", "notice",
        "treasury_decision", "announcement", "proposed_regulation",
    }
    # Dedup: 2 Rev. Rul./Rev. Proc. headings in the fixture (TOC + body)
    # collapse to one each. Total = 1 RR + 1 RP + 2 Notice + 1 TD + 1 Ann + 1 Proposed
    assert len(items) == 7

    by_xid = {it["external_id"]: it for it in items}
    assert "Rev. Rul. 2026-12" in by_xid
    assert "Notice 2026-24" in by_xid
    assert "Notice 2026-25" in by_xid
    assert "T.D. 9999" in by_xid
    assert "Announcement 2026-15" in by_xid
    assert "Proposed Reg 103456-25" in by_xid

    # Source ID structure
    rr = by_xid["Rev. Rul. 2026-12"]
    assert rr["source_id"] == "irs::2026-17::revenue_ruling::2026-12"
    assert rr["org_name"] == IRS_ORG_NAME
    assert rr["category"] == "internal_revenue_bulletin"
    # Summary should include the body text right after the heading
    assert rr["summary"] is not None
    assert "Federal short-term" in rr["summary"]


@pytest.mark.asyncio
async def test_collect_records_two_stage_full_run(httpx_mock, monkeypatch):
    """Index returns 3 issues; we drill down into all 3."""
    monkeypatch.setattr(IrsIrbWorker, "_has_any_with_prefix", lambda self, p: _async_false())

    httpx_mock.add_response(
        url=IRS_IRB_INDEX_URL, method="GET", text=IDX.read_text(encoding="utf-8"),
    )
    body = IRB17.read_text(encoding="utf-8")
    for url in (
        "https://www.irs.gov/irb/2026-17_IRB",
        "https://www.irs.gov/irb/2026-16_IRB",
        "https://www.irs.gov/irb/2025-50_IRB",
    ):
        httpx_mock.add_response(url=url, method="GET", text=body)

    w = IrsIrbWorker()
    w.crawl_delay_s = 0.0
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    # 3 IRB issues * 7 items each (with cutoff_year filter) — note current year
    # is 2026, so cutoff_year = max(2024, 2025) = 2025; all 3 issues qualify.
    assert len(records) == 3 * 7


@pytest.mark.asyncio
async def test_collect_records_skips_known_irbs(httpx_mock, monkeypatch):
    """If _has_any_with_prefix says yes for ALL issues, no drill-down happens."""
    monkeypatch.setattr(
        IrsIrbWorker, "_has_any_with_prefix", lambda self, p: _async_true(),
    )
    httpx_mock.add_response(
        url=IRS_IRB_INDEX_URL, method="GET", text=IDX.read_text(encoding="utf-8"),
    )
    w = IrsIrbWorker()
    w.crawl_delay_s = 0.0
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    assert records == []
    # Only the index was fetched (no IRB issue pages).
    requests = httpx_mock.get_requests()
    assert len(requests) == 1
    assert str(requests[0].url) == IRS_IRB_INDEX_URL


# --- helpers ---------------------------------------------------------------


async def _async_true():
    return True


async def _async_false():
    return False
