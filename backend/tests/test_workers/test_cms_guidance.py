"""Tests for CmsGuidanceWorker (B.11)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from app.workers.cms_guidance import (
    CMS_ORG_NAME,
    QSO_MEMO_URL,
    CmsGuidanceWorker,
    _clean_cell,
    _parse_qso_table,
    _parse_transmittals_table,
    transmittal_url_for_year,
)


FIX_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "cms"
QSO_FIX = FIX_DIR / "qso_memos.html"
TRX_FIX = FIX_DIR / "transmittals_2026.html"


def test_clean_cell_strips_drupal_labels():
    assert _clean_cell("Memo # QSO-26-08-NH") == "QSO-26-08-NH"
    assert _clean_cell("Posting Date 2026-04-08") == "2026-04-08"
    assert _clean_cell("Title  Some Memo Subject") == "Some Memo Subject"
    assert _clean_cell("Fiscal Year 2026") == "2026"
    # No prefix => return as-is
    assert _clean_cell("R13733CP") == "R13733CP"


def test_transmittal_url_for_year_rolls_over():
    assert transmittal_url_for_year(2026).endswith("/2026-transmittals")
    assert transmittal_url_for_year(2027).endswith("/2027-transmittals")


def test_parse_qso_table_extracts_records():
    records = _parse_qso_table(QSO_FIX.read_text(encoding="utf-8"))
    assert len(records) == 3
    by_id = {r["external_id"]: r for r in records}
    rec = by_id["QSO-26-08-NH"]
    assert rec["title"] == "Clarification regarding Nurse Aide Training"
    assert rec["category"] == "qso_policy_memo"
    assert rec["document_type"] == "qso_memo"
    assert rec["url"] == "https://www.cms.gov/medicare/.../qso-26-08-nh"
    assert rec["published_at"] == datetime(2026, 4, 8, 12, 0, 0)
    assert rec["source_id"] == "cms_qso::QSO-26-08-NH"
    # Already-absolute URL must be preserved
    old = by_id["QSO-24-01-NH"]
    assert old["url"] == "https://www.cms.gov/medicare/.../qso-old"


def test_parse_transmittals_table_extracts_subject_and_dates():
    records = _parse_transmittals_table(TRX_FIX.read_text(encoding="utf-8"), 2026)
    assert len(records) == 2
    by_id = {r["external_id"]: r for r in records}
    r1 = by_id["R13733CP"]
    assert r1["title"].startswith("National Fee Schedule")
    assert r1["category"] == "transmittal"
    assert r1["document_type"] == "transmittal"
    assert r1["url"].endswith("/r13733cp")
    assert r1["published_at"] == datetime(2026, 4, 20, 12, 0, 0)
    assert r1["effective_date"] == datetime(2026, 7, 6, 12, 0, 0)
    assert r1["source_id"] == "cms_transmittal::R13733CP"


@pytest.mark.asyncio
async def test_collect_records_combines_qso_and_transmittals(httpx_mock):
    current_year = datetime.utcnow().year
    httpx_mock.add_response(url=QSO_MEMO_URL, text=QSO_FIX.read_text(encoding="utf-8"))
    httpx_mock.add_response(
        url=transmittal_url_for_year(current_year),
        text=TRX_FIX.read_text(encoding="utf-8"),
    )
    w = CmsGuidanceWorker()
    w.crawl_delay_s = 0.0
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    qso = [r for r in records if r["category"] == "qso_policy_memo"]
    transmittals = [r for r in records if r["category"] == "transmittal"]
    # 3 QSO memos but 1 is filtered (2024-01-15 is older than cutoff)
    assert len(qso) == 2, f"expected 2 QSO recs (1 too old), got {len(qso)}"
    assert len(transmittals) == 2

    for r in records:
        assert r["org_name"] == CMS_ORG_NAME
        assert r["record_type"] == "guidance"


@pytest.mark.asyncio
async def test_qso_failure_does_not_block_transmittals(httpx_mock):
    """If QSO 500s, transmittals still collected."""
    current_year = datetime.utcnow().year
    for _ in range(5):
        httpx_mock.add_response(url=QSO_MEMO_URL, status_code=500)
    httpx_mock.add_response(
        url=transmittal_url_for_year(current_year),
        text=TRX_FIX.read_text(encoding="utf-8"),
    )
    w = CmsGuidanceWorker()
    w.crawl_delay_s = 0.0
    w.initial_backoff_s = 0.001
    w.max_backoff_s = 0.002
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()
    assert all(r["category"] == "transmittal" for r in records)
    assert len(records) == 2
