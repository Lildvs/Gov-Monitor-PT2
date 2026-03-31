"""Tests for all Phase 3 workers."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

import httpx

from app.workers.base import BaseWorker
from app.workers.regulations_gov import RegulationsGovWorker
from app.workers.courtlistener import CourtListenerWorker
from app.workers.cspan import CSpanWorker, CSPAN_FEEDS
from app.workers.guidance_scraper import GuidanceScraperWorker
from app.workers.rss_harvester import RssHarvesterWorker
from app.workers.military_directives_worker import (
    MilitaryDirectivesWorker,
    _classify_directive_type,
)
from app.workers.sam_contracts_worker import SamContractsWorker, _parse_amount, _parse_date
from app.workers.intel_community_worker import IntelCommunityWorker, INTEL_FEEDS
from app.workers.testimony_worker import TestimonyWorker, COMMITTEE_FEEDS


class TestRegulationsGovWorker:
    def test_implements_base(self):
        assert isinstance(RegulationsGovWorker(), BaseWorker)

    def test_source_name(self):
        assert RegulationsGovWorker().get_source_name() == "regulations_gov"

    @pytest.mark.asyncio
    async def test_empty_key_returns_empty(self):
        with patch("app.workers.regulations_gov.settings") as mock_settings:
            mock_settings.regulations_gov_api_key = ""
            worker = RegulationsGovWorker()
            result = await worker.poll()
            assert result == []


class TestCourtListenerWorker:
    def test_implements_base(self):
        assert isinstance(CourtListenerWorker(), BaseWorker)

    def test_source_name(self):
        assert CourtListenerWorker().get_source_name() == "courtlistener"

    @pytest.mark.asyncio
    async def test_empty_token_returns_empty(self):
        with patch("app.workers.courtlistener.settings") as mock_settings:
            mock_settings.courtlistener_token = ""
            worker = CourtListenerWorker()
            result = await worker.poll()
            assert result == []


class TestCSpanWorker:
    def test_implements_base(self):
        assert isinstance(CSpanWorker(), BaseWorker)

    def test_source_name(self):
        assert CSpanWorker().get_source_name() == "cspan"

    def test_feeds_exist(self):
        assert len(CSPAN_FEEDS) >= 2
        for url in CSPAN_FEEDS:
            assert url.startswith("https://")


class TestGuidanceScraperWorker:
    def test_implements_base(self):
        assert isinstance(GuidanceScraperWorker(), BaseWorker)

    def test_source_name(self):
        assert GuidanceScraperWorker().get_source_name() == "guidance_scraper"

    @pytest.mark.asyncio
    async def test_schedule(self):
        schedule = await GuidanceScraperWorker().get_schedule()
        assert "120" in schedule


class TestRssHarvesterWorker:
    def test_implements_base(self):
        assert isinstance(RssHarvesterWorker(), BaseWorker)

    def test_source_name(self):
        assert RssHarvesterWorker().get_source_name() == "rss_harvester"

    @pytest.mark.asyncio
    async def test_schedule(self):
        schedule = await RssHarvesterWorker().get_schedule()
        assert "30" in schedule


class TestMilitaryDirectivesWorker:
    def test_implements_base(self):
        assert isinstance(MilitaryDirectivesWorker(), BaseWorker)

    def test_source_name(self):
        assert MilitaryDirectivesWorker().get_source_name() == "military_directives"

    def test_classify_directive_type(self):
        assert _classify_directive_type("DoD Instruction 1234.56") == "instruction"
        assert _classify_directive_type("DoD Directive 5000.01") == "directive"
        assert _classify_directive_type("DoD Manual 4140.01") == "manual"
        assert _classify_directive_type("Memorandum for Record") == "memorandum"
        assert _classify_directive_type("General Order 1") == "order"
        assert _classify_directive_type("Something Else") == "other"
        assert _classify_directive_type("Policy Guidance") == "policy"


class TestSamContractsWorker:
    def test_implements_base(self):
        assert isinstance(SamContractsWorker(), BaseWorker)

    def test_source_name(self):
        assert SamContractsWorker().get_source_name() == "sam_contracts"

    @pytest.mark.asyncio
    async def test_empty_key_returns_empty(self):
        with patch("app.workers.sam_contracts_worker.settings") as mock_settings:
            mock_settings.sam_gov_api_key = ""
            worker = SamContractsWorker()
            result = await worker.poll()
            assert result == []

    def test_parse_amount(self):
        assert _parse_amount("1500.50") == 150050
        assert _parse_amount("$1,000") == 100000
        assert _parse_amount(None) is None
        assert _parse_amount("") is None

    def test_parse_date(self):
        result = _parse_date("01/15/2026")
        assert result is not None
        assert result.month == 1
        assert result.day == 15

        result2 = _parse_date("2026-01-15")
        assert result2 is not None

        assert _parse_date(None) is None
        assert _parse_date("invalid") is None


class TestIntelCommunityWorker:
    def test_implements_base(self):
        assert isinstance(IntelCommunityWorker(), BaseWorker)

    def test_source_name(self):
        assert IntelCommunityWorker().get_source_name() == "intel_community"

    def test_intel_feeds_cover_key_agencies(self):
        assert "National Security Agency" in INTEL_FEEDS
        assert "Office of the Director of National Intelligence" in INTEL_FEEDS
        assert "Central Intelligence Agency" in INTEL_FEEDS

    def test_all_feeds_are_https(self):
        for org_name, urls in INTEL_FEEDS.items():
            for url in urls:
                assert url.startswith("https://"), f"Non-HTTPS feed for {org_name}: {url}"


class TestTestimonyWorker:
    def test_implements_base(self):
        assert isinstance(TestimonyWorker(), BaseWorker)

    def test_source_name(self):
        assert TestimonyWorker().get_source_name() == "testimony"

    def test_committee_feeds_exist(self):
        assert len(COMMITTEE_FEEDS) >= 5

    def test_key_committees_covered(self):
        names = set(COMMITTEE_FEEDS.keys())
        assert any("Armed Services" in n for n in names)
        assert any("Intelligence" in n for n in names)
        assert any("Judiciary" in n for n in names)


class TestAllPhase3WorkersHaveRequiredMethods:
    workers = [
        RegulationsGovWorker(),
        CourtListenerWorker(),
        CSpanWorker(),
        GuidanceScraperWorker(),
        RssHarvesterWorker(),
        MilitaryDirectivesWorker(),
        SamContractsWorker(),
        IntelCommunityWorker(),
        TestimonyWorker(),
    ]

    def test_all_have_poll(self):
        for w in self.workers:
            assert hasattr(w, "poll")

    def test_all_have_get_schedule(self):
        for w in self.workers:
            assert hasattr(w, "get_schedule")

    def test_all_have_get_source_name(self):
        for w in self.workers:
            assert hasattr(w, "get_source_name")

    def test_all_source_names_unique(self):
        names = [w.get_source_name() for w in self.workers]
        assert len(names) == len(set(names)), f"Duplicate source names: {names}"
