"""Tests for MilitaryPressWorker."""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, patch

from app.dateutils import parse_rss_event_date
from app.workers.military_press_worker import (
    MilitaryPressWorker,
    MILITARY_FEEDS,
    USCG_NEWS_HOME,
    _entry_id,
    _parse_uscg_news_html,
)
from app.workers.base import BaseWorker

USCG_FIXTURE_PATH = (
    Path(__file__).resolve().parent.parent
    / "fixtures"
    / "uscg"
    / "news_home_with_maritime_commons.html"
)


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Feed</title>
    <item>
      <title>Military Exercise Alpha Concludes</title>
      <link>https://www.defense.gov/News/Releases/Release/Article/123456/</link>
      <description>A joint military exercise involving multiple branches has concluded.</description>
      <pubDate>Mon, 01 Jan 2026 12:00:00 GMT</pubDate>
    </item>
    <item>
      <title>New Equipment Fielding Announced</title>
      <link>https://www.defense.gov/News/Releases/Release/Article/654321/</link>
      <description>The Department of Defense announces fielding of new systems.</description>
      <pubDate>Tue, 02 Jan 2026 08:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>"""


class TestMilitaryPressWorkerInterface:
    def test_implements_base_worker(self):
        worker = MilitaryPressWorker()
        assert isinstance(worker, BaseWorker)

    def test_source_name(self):
        worker = MilitaryPressWorker()
        assert worker.get_source_name() == "military_press"

    @pytest.mark.asyncio
    async def test_get_schedule(self):
        worker = MilitaryPressWorker()
        schedule = await worker.get_schedule()
        assert "interval" in schedule
        assert "60" in schedule


class TestMilitaryFeeds:
    def test_all_branches_have_feeds(self):
        expected = {
            "Department of Defense",
            "Department of the Army",
            "Department of the Navy",
            "United States Marine Corps",
            "Department of the Air Force",
            "United States Space Force",
            "United States Coast Guard",
        }
        assert set(MILITARY_FEEDS.keys()) == expected

    def test_all_feeds_are_urls(self):
        for org_name, urls in MILITARY_FEEDS.items():
            assert len(urls) > 0, f"{org_name} has no feeds"
            for url in urls:
                assert url.startswith("https://"), f"Feed URL not HTTPS: {url}"


class TestEntryId:
    def test_deterministic(self):
        id1 = _entry_id("http://feed.com", "http://link.com", "Title")
        id2 = _entry_id("http://feed.com", "http://link.com", "Title")
        assert id1 == id2

    def test_different_inputs_different_ids(self):
        id1 = _entry_id("http://feed1.com", "http://link.com", "Title")
        id2 = _entry_id("http://feed2.com", "http://link.com", "Title")
        assert id1 != id2

    def test_length(self):
        eid = _entry_id("a", "b", "c")
        assert len(eid) == 40


class TestParsePublished:
    """Now exercises the shared ``parse_rss_event_date`` helper."""

    def test_valid_parsed_time(self):
        entry = {"published_parsed": (2026, 1, 15, 12, 0, 0, 0, 15, 0)}
        result = parse_rss_event_date(entry)
        assert result is not None
        assert result.year == 2026
        assert result.month == 1

    def test_missing_returns_none(self):
        assert parse_rss_event_date({}) is None

    def test_invalid_returns_none(self):
        entry = {"published_parsed": "not-a-tuple"}
        assert parse_rss_event_date(entry) is None


class TestMilitaryPressWorkerPoll:
    @pytest.mark.asyncio
    async def test_poll_parses_rss(self):
        import httpx

        worker = MilitaryPressWorker()

        request = httpx.Request("GET", "https://www.defense.gov/rss")
        mock_response = httpx.Response(200, text=SAMPLE_RSS, request=request)

        async def mock_persist(records):
            return len(records)

        with patch.object(httpx.AsyncClient, "get", new_callable=AsyncMock, return_value=mock_response), \
             patch.object(worker, "_persist", side_effect=mock_persist):
            results = await worker.poll()

        assert len(results) > 0
        first = results[0]
        assert "source_id" in first
        assert "title" in first
        assert "url" in first
        assert first["event_type"] == "press_release"

    @pytest.mark.asyncio
    async def test_poll_handles_network_errors(self):
        import httpx

        worker = MilitaryPressWorker()

        with patch.object(
            httpx.AsyncClient,
            "get",
            new_callable=AsyncMock,
            side_effect=httpx.ConnectError("Connection refused"),
        ):
            results = await worker.poll()

        assert isinstance(results, list)


class TestUSCGNewsParser:
    """``_parse_uscg_news_html`` covers the live USCG newsroom DOM.

    Two distinct content blocks coexist on news.uscg.mil:
      1. Top "card grid" (``a.dod2-card``) where dates are inline in
         ``.dod2-object-eyebrow-date``.
      2. Bottom "Maritime Commons" DNN list where dates live in a sibling
         ``<div>`` immediately preceding each ``<div class='item'>``.
    """

    @staticmethod
    def _parse_fixture() -> list[dict]:
        html = USCG_FIXTURE_PATH.read_text(encoding="utf-8")
        return _parse_uscg_news_html(
            html,
            source_key_url=USCG_NEWS_HOME,
            org_name="United States Coast Guard",
        )

    def test_card_grid_entries_keep_eyebrow_date_path(self):
        entries = self._parse_fixture()
        cards = [e for e in entries if "/News-Releases/Article/" in e["url"]]
        assert len(cards) == 2, "expected both fixture cards to be picked up"
        for entry in cards:
            assert entry["published_at"] is not None
            assert entry["published_at"].year == 2026
            assert entry["published_at"].month == 4

    def test_maritime_commons_entries_extract_sibling_date(self):
        """The 5 fixture maritime-commons items must yield 3 with parsed dates."""
        entries = self._parse_fixture()
        mc = [e for e in entries if "/maritime-commons/Article/" in e["url"]]

        with_date = [e for e in mc if e["published_at"] is not None]
        without_date = [e for e in mc if e["published_at"] is None]

        assert len(with_date) == 3, (
            f"expected 3 maritime items with parsed dates, got {len(with_date)}: "
            f"{[e['title'][:40] for e in with_date]}"
        )
        assert len(without_date) == 2, (
            "expected the orphan + long-text-sibling items to leave published_at None"
        )

    def test_maritime_commons_routed_to_guidance(self):
        entries = self._parse_fixture()
        mc = [e for e in entries if "/maritime-commons/Article/" in e["url"]]
        assert len(mc) == 5
        for entry in mc:
            assert entry["record_type"] == "guidance", (
                f"maritime-commons items must be routed to guidance, got "
                f"{entry.get('record_type')!r} for {entry['title'][:40]!r}"
            )
            assert entry.get("category"), "guidance entries must carry a category"

    def test_card_grid_routed_to_press(self):
        entries = self._parse_fixture()
        cards = [e for e in entries if "/News-Releases/Article/" in e["url"]]
        for entry in cards:
            assert entry["record_type"] == "press", (
                f"news-release card-grid items must remain press, got "
                f"{entry.get('record_type')!r}"
            )

    def test_long_sibling_text_not_misparsed_as_date(self):
        entries = self._parse_fixture()
        long_sibling = next(
            e for e in entries if "long-text-sibling" in e["url"]
        )
        assert long_sibling["published_at"] is None

    def test_orphan_item_without_sibling_date_does_not_raise(self):
        entries = self._parse_fixture()
        orphan = next(
            e for e in entries if "orphan-item-no-date" in e["url"]
        )
        assert orphan["published_at"] is None
        assert orphan["record_type"] == "guidance"  # still routed correctly

    def test_stray_span_title_outside_div_item_is_ignored(self):
        entries = self._parse_fixture()
        urls = {e["url"] for e in entries}
        assert not any("/Search/Article/" in u for u in urls), (
            "tightened selector must skip span.title links outside div.item"
        )
