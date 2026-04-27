"""Tests for FOIA releases worker."""

from __future__ import annotations

import pytest
from app.dateutils import parse_rss_event_date
from app.workers.foia_worker import FoiaWorker, _entry_id, FOIA_FEEDS
from app.workers.base import BaseWorker


class TestFoiaWorkerInterface:
    def test_implements_base_worker(self):
        worker = FoiaWorker()
        assert isinstance(worker, BaseWorker)

    def test_source_name(self):
        worker = FoiaWorker()
        assert worker.get_source_name() == "foia_releases"


class TestEntryId:
    def test_deterministic(self):
        a = _entry_id("http://test.com/rss", "http://test.com/1", "Title A")
        b = _entry_id("http://test.com/rss", "http://test.com/1", "Title A")
        assert a == b

    def test_different_for_different_input(self):
        a = _entry_id("http://test.com/rss", "http://test.com/1", "Title A")
        b = _entry_id("http://test.com/rss", "http://test.com/2", "Title B")
        assert a != b

    def test_length(self):
        result = _entry_id("url", "link", "title")
        assert len(result) == 40


class TestParsePublished:
    """Now exercises the shared ``parse_rss_event_date`` helper."""

    def test_with_published_parsed(self):
        entry = {"published_parsed": (2026, 3, 15, 12, 0, 0, 0, 0, 0)}
        result = parse_rss_event_date(entry)
        assert result is not None
        assert result.year == 2026
        assert result.month == 3

    def test_with_none(self):
        entry = {}
        assert parse_rss_event_date(entry) is None

    def test_with_updated_parsed(self):
        entry = {"updated_parsed": (2025, 1, 1, 0, 0, 0, 0, 0, 0)}
        result = parse_rss_event_date(entry)
        assert result is not None
        assert result.year == 2025


class TestFoiaFeeds:
    def test_has_cia(self):
        assert "Central Intelligence Agency" in FOIA_FEEDS

    def test_has_nsa(self):
        assert "National Security Agency" in FOIA_FEEDS

    def test_feeds_are_lists(self):
        for agency, urls in FOIA_FEEDS.items():
            assert isinstance(urls, list), f"{agency} feeds should be a list"
            assert len(urls) > 0, f"{agency} should have at least one feed URL"
