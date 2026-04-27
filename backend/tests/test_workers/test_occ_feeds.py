"""Tests for OccFeedsWorker (B.6)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workers.occ_feeds import (
    OCC_FEEDS,
    OCC_ORG_NAME,
    OccFeedsWorker,
    _occ_external_id,
)


FIX_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "occ"

FEED_FILES = {
    "https://occ.gov/rss/occ_bulletins.xml": FIX_DIR / "bulletins.xml",
    "https://occ.gov/rss/occ_news.xml": FIX_DIR / "news.xml",
    "https://occ.gov/rss/occ-community-affairs.xml": FIX_DIR / "community.xml",
    "https://occ.gov/rss/occ-publications.xml": FIX_DIR / "publications.xml",
    "https://occ.gov/rss/occ-speeches.xml": FIX_DIR / "speeches.xml",
    "https://occ.gov/rss/occ-congressional-testimony.xml": FIX_DIR / "testimony.xml",
}


def test_external_id_for_bulletin():
    assert _occ_external_id(
        "https://occ.gov/news-issuances/bulletins/2026/bulletin-2026-12.html"
    ) == "OCC 2026-12"


def test_external_id_for_news_release():
    assert _occ_external_id(
        "https://occ.gov/news-issuances/news-releases/2026/nr-occ-2026-42.html"
    ) == "nr-occ-2026-42"


def test_external_id_unrecognized():
    assert _occ_external_id("https://occ.gov/random/page.html") is None


@pytest.mark.asyncio
async def test_collect_records_routes_correctly(httpx_mock):
    for url, path in FEED_FILES.items():
        httpx_mock.add_response(url=url, method="GET", text=path.read_text(encoding="utf-8"))

    w = OccFeedsWorker()
    w.crawl_delay_s = 0.0
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    # 2 bulletins + 1 news + 1 community + 1 publication => 5 guidance
    # 1 speech + 1 testimony => 2 press
    guidance = [r for r in records if r["record_type"] == "guidance"]
    press = [r for r in records if r["record_type"] == "press"]
    assert len(guidance) == 5, f"got {len(guidance)} guidance: {[r['title'] for r in guidance]}"
    assert len(press) == 2, f"got {len(press)} press: {[r['title'] for r in press]}"

    by_dt = {r["title"]: r for r in records}
    bul = by_dt["OCC Bulletin 2026-12: Operational Risk Management"]
    assert bul["document_type"] == "bulletin"
    assert bul["external_id"] == "OCC 2026-12"
    assert bul["category"] == "bulletin"

    speech = by_dt["Acting Comptroller Remarks at the National Banking Conference"]
    assert speech["record_type"] == "press"
    assert speech["event_type"] == "speech"
    assert speech["source"] == OCC_ORG_NAME

    testimony = by_dt["Testimony Before the House Financial Services Committee"]
    assert testimony["record_type"] == "press"
    assert testimony["event_type"] == "testimony"

    # All have unique source_ids namespaced by document_type to prevent
    # collision if the same URL ever appears in two feeds.
    sids = [r["source_id"] for r in records]
    assert len(sids) == len(set(sids))


@pytest.mark.asyncio
async def test_individual_feed_failure_doesnt_block_others(httpx_mock):
    # Bulletins 500s; everything else succeeds.
    httpx_mock.add_response(
        url="https://occ.gov/rss/occ_bulletins.xml", method="GET", status_code=500,
    )
    httpx_mock.add_response(
        url="https://occ.gov/rss/occ_bulletins.xml", method="GET", status_code=500,
    )
    httpx_mock.add_response(
        url="https://occ.gov/rss/occ_bulletins.xml", method="GET", status_code=500,
    )
    httpx_mock.add_response(
        url="https://occ.gov/rss/occ_bulletins.xml", method="GET", status_code=500,
    )
    httpx_mock.add_response(
        url="https://occ.gov/rss/occ_bulletins.xml", method="GET", status_code=500,
    )
    for url, path in FEED_FILES.items():
        if "bulletins" in url:
            continue
        httpx_mock.add_response(url=url, method="GET", text=path.read_text(encoding="utf-8"))

    w = OccFeedsWorker()
    w.crawl_delay_s = 0.0
    w.initial_backoff_s = 0.001
    w.max_backoff_s = 0.002
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    # 0 bulletins (failed) + 1 news + 1 community + 1 publication + 1 speech + 1 testimony = 5
    assert len(records) == 5
    titles = {r["title"] for r in records}
    assert "OCC Bulletin 2026-12: Operational Risk Management" not in titles
