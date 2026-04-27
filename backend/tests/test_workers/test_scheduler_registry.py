"""Tests verifying scheduler.py registers the expected worker set.

Updated for Phase B (B.15): Phase-B federal guidance/press workers are
registered in a separate ``_PHASE_B_JOBS`` list with staggered start
times. The total job count is ``len(_JOBS) + len(_PHASE_B_JOBS)``.
"""

from __future__ import annotations

from app.workers import scheduler as sched


# Pre-Phase-B legacy worker classes that must remain registered.
EXPECTED_LEGACY_WORKERS = [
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
    "StateGovWorker",
    "StateCourtFeedsWorker",
]

# Phase B (B.15) federal guidance/press workers.
EXPECTED_PHASE_B_WORKERS = [
    "CisaAdvisoriesWorker",
    "DojPressWorker",
    "OccFeedsWorker",
    "OshaLoiWorker",
    "CmsGuidanceWorker",
    "IrsIrbWorker",
    "FdaGuidanceWorker",
    "DojJmTitlesWorker",
]


def test_scheduler_registers_all_legacy_workers():
    classes_in_jobs = {cls.__name__ for cls, *_ in sched._JOBS}
    for w in EXPECTED_LEGACY_WORKERS:
        assert w in classes_in_jobs, (
            f"{w} not found in scheduler._JOBS (legacy registration)"
        )


def test_scheduler_registers_all_phase_b_workers():
    classes_in_phase_b = {cls.__name__ for cls, *_ in sched._PHASE_B_JOBS}
    for w in EXPECTED_PHASE_B_WORKERS:
        assert w in classes_in_phase_b, (
            f"{w} not found in scheduler._PHASE_B_JOBS"
        )


def test_scheduler_total_job_count_matches_lists():
    """Total scheduler jobs must equal the sum of legacy + Phase-B lists."""
    expected_total = len(sched._JOBS) + len(sched._PHASE_B_JOBS)
    actual_jobs = sched._build_jobs()
    assert len(actual_jobs) == expected_total, (
        f"Expected {expected_total} scheduler jobs, got {len(actual_jobs)}"
    )
    # Sanity: the Phase B count must equal the number of expected Phase B
    # worker classes — guarding against accidental drop / duplication.
    assert len(sched._PHASE_B_JOBS) == len(EXPECTED_PHASE_B_WORKERS), (
        f"Phase B job list size {len(sched._PHASE_B_JOBS)} != "
        f"{len(EXPECTED_PHASE_B_WORKERS)} expected workers"
    )


def test_phase_b_jobs_have_unique_initial_offsets():
    """Stagger guarantee: no two Phase-B jobs start at the same instant."""
    offsets = [offset for *_, offset in sched._PHASE_B_JOBS]
    assert len(set(offsets)) == len(offsets), (
        f"Phase B initial offsets must be unique, got {offsets}"
    )


def test_phase_b_jobs_have_unique_ids():
    ids = [job_id for _cls, _kw, job_id, _off in sched._PHASE_B_JOBS]
    assert len(set(ids)) == len(ids), (
        f"Phase B job ids must be unique, got {ids}"
    )
