"""Tests for MilitaryPressWorker."""

from __future__ import annotations

import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, patch

from app.workers.military_press_worker import (
    MilitaryPressWorker,
    MILITARY_FEEDS,
    _entry_id,
    _parse_published,
)
from app.workers.base import BaseWorker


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
    def test_valid_parsed_time(self):
        entry = {"published_parsed": (2026, 1, 15, 12, 0, 0, 0, 15, 0)}
        result = _parse_published(entry)
        assert result is not None
        assert result.year == 2026
        assert result.month == 1

    def test_missing_returns_none(self):
        assert _parse_published({}) is None

    def test_invalid_returns_none(self):
        entry = {"published_parsed": "not-a-tuple"}
        assert _parse_published(entry) is None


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
