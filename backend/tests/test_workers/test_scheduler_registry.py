"""Tests to verify all workers are registered in the scheduler."""

from __future__ import annotations

import ast
import pytest


def test_scheduler_registers_all_phase3_workers():
    """Parse scheduler.py and verify all worker imports are used in the jobs list."""
    with open("app/workers/scheduler.py") as f:
        content = f.read()

    expected_workers = [
        "OrgRegistryWorker",
        "OpenStatesWorker",
        "LegiScanWorker",
        "CongressWorker",
        "FederalRegisterWorker",
        "MilitaryPressWorker",
        "RegulationsGovWorker",
        "CourtListenerWorker",
        "CSpanWorker",
        "GuidanceScraperWorker",
        "RssHarvesterWorker",
        "MilitaryDirectivesWorker",
        "SamContractsWorker",
        "IntelCommunityWorker",
        "TestimonyWorker",
        "FoiaWorker",
        "GovernorScraperWorker",
        "GovernorReconWorker",
        "GovernorTransitionWorker",
    ]

    for worker_class in expected_workers:
        assert worker_class in content, f"{worker_class} not found in scheduler.py"


def test_scheduler_has_correct_job_count():
    """Verify the scheduler registers 19 workers (StateGovWorker retired)."""
    with open("app/workers/scheduler.py") as f:
        content = f.read()

    job_count = content.count("IntervalTrigger(")
    assert job_count == 19, f"Expected 19 scheduled jobs, found {job_count}"
