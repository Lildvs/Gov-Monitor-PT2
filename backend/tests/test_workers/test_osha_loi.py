"""Tests for OshaLoiWorker (B.5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workers.osha_loi import OSHA_FEED_URL, OSHA_ORG_NAME, OshaLoiWorker


FIX_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "osha"
FEED_FIX = FIX_DIR / "standardinterpretations.xml"


@pytest.mark.asyncio
async def test_collect_records_parses_5_entry_window(httpx_mock):
    httpx_mock.add_response(
        url=OSHA_FEED_URL, method="GET",
        text=FEED_FIX.read_text(encoding="utf-8"),
    )
    w = OshaLoiWorker()
    w.crawl_delay_s = 0.0
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    assert len(records) == 5
    for r in records:
        assert r["record_type"] == "guidance"
        assert r["org_name"] == OSHA_ORG_NAME
        assert r["document_type"] == "letter_of_interpretation"
        assert r["category"] == "letter_of_interpretation"
        assert r["url"].startswith("https://www.osha.gov/laws-regs/standardinterpretations/")
        assert r["source_id"].startswith("osha_loi::")
        assert r["external_id"] is not None
        assert r["published_at"] is not None
        assert r["publication_date"] == r["published_at"]


@pytest.mark.asyncio
async def test_external_id_format(httpx_mock):
    httpx_mock.add_response(
        url=OSHA_FEED_URL, method="GET",
        text=FEED_FIX.read_text(encoding="utf-8"),
    )
    w = OshaLoiWorker()
    w.crawl_delay_s = 0.0
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    by_url = {r["url"]: r for r in records}
    assert by_url["https://www.osha.gov/laws-regs/standardinterpretations/2026-04-10"]["external_id"] == "2026-04-10"
    assert by_url["https://www.osha.gov/laws-regs/standardinterpretations/2026-03-28-0"]["external_id"] == "2026-03-28-0"


@pytest.mark.asyncio
async def test_returns_empty_on_fetch_failure(httpx_mock):
    httpx_mock.add_response(url=OSHA_FEED_URL, method="GET", status_code=403)
    w = OshaLoiWorker()
    w.crawl_delay_s = 0.0
    try:
        out = await w._collect_records()
    finally:
        await w.aclose()
    assert out == []
