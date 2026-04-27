"""Tests for DojPressWorker (B.7)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workers.doj_press import (
    DOJ_ORG_NAME,
    DOJ_PRESS_FEED_URL,
    DojPressWorker,
    _classify_event_type,
)


FIX_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "doj"
FEED_FIX = FIX_DIR / "news_rss.xml"


def test_classify_event_type_press_release_paths():
    assert _classify_event_type(
        "https://www.justice.gov/opa/pr/department-announces-x", "Title",
    ) == "press_release"
    assert _classify_event_type(
        "https://www.justice.gov/usao-edtx/pr/four-charged", "Title",
    ) == "press_release"
    assert _classify_event_type(
        "https://www.justice.gov/crt/pr/civil-rights-action", "Title",
    ) == "press_release"


def test_classify_event_type_drops_events_blogs():
    assert _classify_event_type(
        "https://www.justice.gov/oip/event/fy26-q4-data-due", "Title",
    ) is None
    assert _classify_event_type(
        "https://www.justice.gov/opa/blog/post-title", "Title",
    ) is None


def test_classify_event_type_statement_fallback():
    # No /pr/ in path but title says "Statement of …"
    assert _classify_event_type(
        "https://www.justice.gov/ag/page/statement-x",
        "Statement of the Attorney General on Hate Crimes Awareness Month",
    ) == "statement"


@pytest.mark.asyncio
async def test_collect_records_filters_and_routes(httpx_mock):
    httpx_mock.add_response(
        url=DOJ_PRESS_FEED_URL, method="GET",
        text=FEED_FIX.read_text(encoding="utf-8"),
    )
    w = DojPressWorker()
    w.crawl_delay_s = 0.0
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    titles = [r["title"] for r in records]
    # 2 press releases (opa/pr + usao-edtx/pr) + 1 statement = 3
    assert len(records) == 3, f"got {titles}"
    assert "Department of Justice Announces Indictment in Cyber Fraud Case" in titles
    assert "U.S. Attorney's Office Texas Eastern District Charges Four in Conspiracy" in titles
    assert "Statement of the Attorney General on Hate Crimes Awareness Month" in titles
    # Event item dropped
    assert "FY26 Q4 Data Due" not in titles
    # Old item dropped (cutoff)
    assert "Old Press Release From 2 Years Ago Should Be Filtered" not in titles

    for r in records:
        assert r["record_type"] == "press"
        assert r["org_name"] == DOJ_ORG_NAME
        assert r["source"] == DOJ_ORG_NAME
        assert r["source_id"].startswith("doj_press::")
        assert r["event_type"] in {"press_release", "statement"}


@pytest.mark.asyncio
async def test_collect_returns_empty_on_failure(httpx_mock):
    httpx_mock.add_response(url=DOJ_PRESS_FEED_URL, method="GET", status_code=403)
    w = DojPressWorker()
    w.crawl_delay_s = 0.0
    try:
        out = await w._collect_records()
    finally:
        await w.aclose()
    assert out == []
