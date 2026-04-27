"""Tests for CisaAdvisoriesWorker (B.4)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.workers.cisa_advisories import (
    CISA_FEED_URL,
    CISA_ORG_NAME,
    CisaAdvisoriesWorker,
    _classify_document_type,
    _summary_from_advisory_html,
)


FIX_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "cisa"
FEED_FIX = FIX_DIR / "cisa_all.xml"
ADV_FIX = FIX_DIR / "sample_advisory.html"


def test_classify_document_type_alerts():
    assert _classify_document_type("CISA Issues Alert on Active Exploitation") == "alert"
    assert _classify_document_type("CISA Releases Alert About Vendor X") == "alert"
    assert _classify_document_type("Joint Cybersecurity Advisory: Vendor X") == "advisory"
    assert _classify_document_type("ICS Advisory: Industrial Control System") == "advisory"


def test_summary_from_advisory_html_extracts_first_three_sections():
    html = ADV_FIX.read_text(encoding="utf-8")
    out = _summary_from_advisory_html(html)
    assert out is not None
    # Must contain first 3 headings.
    assert "Summary" in out
    assert "Technical Details" in out
    assert "Recommended Mitigations" in out
    # Must NOT contain the 4th heading.
    assert "Indicators of Compromise" not in out


def test_summary_from_advisory_html_returns_none_for_empty():
    assert _summary_from_advisory_html("") is None
    assert _summary_from_advisory_html("<html></html>") is None


@pytest.mark.asyncio
async def test_collect_records_parses_feed_and_filters_old(httpx_mock):
    feed_xml = FEED_FIX.read_text(encoding="utf-8")
    adv_html = ADV_FIX.read_text(encoding="utf-8")
    httpx_mock.add_response(url=CISA_FEED_URL, method="GET", text=feed_xml)
    # The empty-description alert will trigger an HTML fallback fetch.
    httpx_mock.add_response(
        url="https://www.cisa.gov/news-events/alerts/al26-088a",
        method="GET", text=adv_html,
    )

    w = CisaAdvisoriesWorker()
    w.crawl_delay_s = 0.0
    w.initial_backoff_s = 0.01
    w.max_backoff_s = 0.02
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    titles = [r["title"] for r in records]
    assert "Joint Cybersecurity Advisory: Vendor X Compromise" in titles
    assert "CISA Issues Alert on Active Exploitation of CVE-2026-00001" in titles
    assert "ICS Advisory: Industrial Control System Vendor Y" in titles
    # Old item must be filtered (older than 365 days).
    assert "Old Advisory From 2 Years Ago (should be filtered)" not in titles

    by_title = {r["title"]: r for r in records}

    # external_id extraction
    assert by_title["Joint Cybersecurity Advisory: Vendor X Compromise"]["external_id"] == "aa26-104a"
    assert by_title["ICS Advisory: Industrial Control System Vendor Y"]["external_id"] == "icsa-26-001-01"
    assert by_title["CISA Issues Alert on Active Exploitation of CVE-2026-00001"]["external_id"] == "al26-088a"

    # document_type classification
    assert by_title["CISA Issues Alert on Active Exploitation of CVE-2026-00001"]["document_type"] == "alert"
    assert by_title["Joint Cybersecurity Advisory: Vendor X Compromise"]["document_type"] == "advisory"

    # All routed to guidance + correct org
    for r in records:
        assert r["record_type"] == "guidance"
        assert r["org_name"] == CISA_ORG_NAME
        assert r["category"] == "cybersecurity_advisory"
        assert r["source_id"].startswith("cisa::")

    # Empty-description alert got a non-empty summary from the fallback.
    alert = by_title["CISA Issues Alert on Active Exploitation of CVE-2026-00001"]
    assert alert["summary"] is not None
    assert "Summary" in alert["summary"]


@pytest.mark.asyncio
async def test_collect_records_returns_empty_when_feed_403(httpx_mock):
    # Three 403s exhaust the default 5-attempt budget? No, 4xx terminates early.
    httpx_mock.add_response(url=CISA_FEED_URL, method="GET", status_code=403)
    w = CisaAdvisoriesWorker()
    w.crawl_delay_s = 0.0
    w.initial_backoff_s = 0.01
    try:
        out = await w._collect_records()
    finally:
        await w.aclose()
    assert out == []
