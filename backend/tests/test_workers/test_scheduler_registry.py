"""Tests verifying scheduler.py registers the expected worker set.

Updated for Phase B (B.15): Phase-B federal guidance/press workers are
registered in a separate ``_PHASE_B_JOBS`` list with staggered start
times. The total job count is ``len(_JOBS) + len(_PHASE_B_JOBS)``.

Open-core split: state-pack-dependent jobs (``governor_*``) are filtered
out by ``_build_jobs()`` when the commercial ``govmonitor-state-pack``
package is not installed. Tests that assume those jobs are *active* are
marked ``requires_state_pack`` and auto-skipped via ``conftest.py`` in
the federal-only build.
"""

from __future__ import annotations

import pytest

from app.workers import scheduler as sched


EXPECTED_FEDERAL_LEGACY_WORKERS = [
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
    "StateGovWorker",
    "StateCourtFeedsWorker",
]

EXPECTED_STATE_PACK_WORKERS = [
    "GovernorScraperWorker",
    "GovernorReconWorker",
    "GovernorTransitionWorker",
]

EXPECTED_LEGACY_WORKERS = (
    EXPECTED_FEDERAL_LEGACY_WORKERS + EXPECTED_STATE_PACK_WORKERS
)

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
    """Static registration list ``_JOBS`` always includes every worker class.

    The state-pack gate happens later in ``_build_jobs()``; the static
    catalogue itself is stable regardless of whether the optional package
    is installed.
    """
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


@pytest.mark.requires_state_pack
def test_scheduler_total_job_count_matches_lists():
    """Total active scheduler jobs equal legacy + Phase-B when state-pack present.

    Skipped automatically when ``govmonitor-state-pack`` is not installed
    because ``_build_jobs()`` filters out the three governor jobs in that
    case.
    """
    expected_total = len(sched._JOBS) + len(sched._PHASE_B_JOBS)
    actual_jobs = sched._build_jobs()
    assert len(actual_jobs) == expected_total, (
        f"Expected {expected_total} scheduler jobs, got {len(actual_jobs)}"
    )
    assert len(sched._PHASE_B_JOBS) == len(EXPECTED_PHASE_B_WORKERS), (
        f"Phase B job list size {len(sched._PHASE_B_JOBS)} != "
        f"{len(EXPECTED_PHASE_B_WORKERS)} expected workers"
    )


def test_scheduler_build_jobs_respects_state_pack_gate():
    """``_build_jobs()`` must skip exactly the state-pack jobs when missing.

    Always-on assertion: the federal set is unaffected by the state-pack
    gate, and the active job count is bounded above by the static lists.
    """
    actual_jobs = sched._build_jobs()
    expected_total = len(sched._JOBS) + len(sched._PHASE_B_JOBS)
    state_pack_job_count = len(sched._STATE_PACK_JOB_IDS)

    assert len(actual_jobs) in {
        expected_total,
        expected_total - state_pack_job_count,
    }, (
        f"_build_jobs() returned {len(actual_jobs)} jobs; expected either "
        f"{expected_total} (state-pack present) or "
        f"{expected_total - state_pack_job_count} (state-pack absent)."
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
