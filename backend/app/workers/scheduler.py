from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta

import redis.asyncio as aioredis
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from app.tasks.data_retention import run_data_retention
from app.tasks.dead_bill_sweeper import run_dead_bill_sweeper

from app.config import settings
from app.database import async_session
from app.models.data_source import DataSourceStatus
from app.workers.base import BaseWorker
from app.workers.congress import CongressWorker
from app.workers.federal_register import FederalRegisterWorker
from app.workers.legiscan import LegiScanWorker
from app.workers.courtlistener import CourtListenerWorker
from app.workers.foia_worker import FoiaWorker
from app.workers.cspan import CSpanWorker
from app.workers.guidance_scraper import GuidanceScraperWorker
from app.workers.intel_community_worker import IntelCommunityWorker
from app.workers.military_directives_worker import MilitaryDirectivesWorker
from app.workers.military_press_worker import MilitaryPressWorker
from app.workers.openstates import OpenStatesWorker
from app.workers.org_registry_worker import OrgRegistryWorker
from app.workers.regulations_gov import RegulationsGovWorker
from app.workers.rss_harvester import RssHarvesterWorker
from app.workers.sam_contracts_worker import SamContractsWorker
from app.workers.testimony_worker import TestimonyWorker
from app.workers.governor_scraper import GovernorScraperWorker, GovernorReconWorker
from app.workers.governor_transition import GovernorTransitionWorker
from app.workers.state_court_feeds import StateCourtFeedsWorker
from app.workers.state_gov_worker import StateGovWorker

# Phase B federal guidance/press workers (registered 2026-Q2 per plan B.15).
from app.workers.cisa_advisories import CisaAdvisoriesWorker
from app.workers.cms_guidance import CmsGuidanceWorker
from app.workers.doj_jm_titles import DojJmTitlesWorker
from app.workers.doj_press import DojPressWorker
from app.workers.fda_guidance import FdaGuidanceWorker
from app.workers.irs_irb import IrsIrbWorker
from app.workers.occ_feeds import OccFeedsWorker
from app.workers.osha_loi import OshaLoiWorker

logger = logging.getLogger(__name__)


async def _get_or_create_status(session, source_name: str) -> DataSourceStatus:
    result = await session.execute(
        select(DataSourceStatus).where(DataSourceStatus.source_name == source_name),
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = DataSourceStatus(source_name=source_name)
        session.add(row)
        await session.flush()
    return row


async def run_worker(worker: BaseWorker) -> None:
    name = worker.get_source_name()
    async with async_session() as session:
        row = await _get_or_create_status(session, name)
        row.status = "polling"
        row.last_poll_at = datetime.utcnow()
        await session.commit()

    try:
        results = await worker.poll()
        count = len(results)
        async with async_session() as session:
            row = await _get_or_create_status(session, name)
            row.status = "idle"
            row.records_fetched = count
            row.last_success_at = datetime.utcnow()
            await session.commit()

        if count > 0:
            await _broadcast_update(name, count)
    except Exception:
        logger.exception("Worker %s failed", name)
        async with async_session() as session:
            row = await _get_or_create_status(session, name)
            row.error_count += 1
            row.status = "idle"
            await session.commit()


async def _broadcast_update(source: str, count: int) -> None:
    """Publish a data_update message through Redis pub/sub for WebSocket fan-out."""
    try:
        payload = json.dumps({
            "type": "data_update",
            "source": source,
            "count": count,
        })
        async with aioredis.from_url(settings.redis_url) as client:
            await client.publish("govdashboard:ws", payload)
    except Exception:
        logger.warning("Failed to broadcast update for %s", source, exc_info=True)


_JOBS: list[tuple[type, dict, str]] = [
    (OrgRegistryWorker, {"hours": 168}, "org_registry"),
    (OpenStatesWorker, {"hours": 24}, "openstates"),
    (LegiScanWorker, {"minutes": 30}, "legiscan"),
    (CongressWorker, {"minutes": 5}, "congress_gov"),
    (FederalRegisterWorker, {"minutes": 10}, "federal_register"),
    (MilitaryPressWorker, {"minutes": 60}, "military_press"),
    (RegulationsGovWorker, {"minutes": 15}, "regulations_gov"),
    (CourtListenerWorker, {"minutes": 30}, "courtlistener"),
    (CSpanWorker, {"minutes": 60}, "cspan"),
    (GuidanceScraperWorker, {"minutes": 120}, "guidance_scraper"),
    (RssHarvesterWorker, {"minutes": 30}, "rss_harvester"),
    (MilitaryDirectivesWorker, {"minutes": 360}, "military_directives"),
    (SamContractsWorker, {"minutes": 120}, "sam_contracts"),
    (IntelCommunityWorker, {"minutes": 120}, "intel_community"),
    (TestimonyWorker, {"minutes": 120}, "testimony"),
    (FoiaWorker, {"minutes": 360}, "foia_releases"),
    (GovernorScraperWorker, {"minutes": 120}, "governor_scraper"),
    (GovernorReconWorker, {"days": 30}, "governor_recon"),
    (GovernorTransitionWorker, {"days": 7}, "governor_transition"),
    (StateGovWorker, {"minutes": 60}, "state_gov"),
    (StateCourtFeedsWorker, {"minutes": 30}, "state_court_feeds"),
]


# Phase B federal guidance/press workers — separated from `_JOBS` so we can
# stagger their initial first-fire times across a 16-minute window. This
# matters because some Phase-B workers share an httpx connection pool and
# Playwright browser launch, and DOJ/FDA workers consume substantial
# wall-time per poll (90 s and ~3-5 min respectively). Spreading the first
# fires also keeps the event loop responsive during cold-boot.
#
# Cadences match worker class ``schedule_minutes`` and the per-feed
# ``poll_interval_minutes`` in alembic migration ``f6a7b8c9d0e1``.
_PHASE_B_JOBS: list[tuple[type, dict, str, int]] = [
    # (worker_cls, IntervalTrigger kwargs, scheduler job_id, initial_offset_seconds)
    (CisaAdvisoriesWorker, {"minutes": 30},  "cisa_advisories",  0),
    (DojPressWorker,       {"minutes": 30},  "doj_press",        120),
    (OccFeedsWorker,       {"minutes": 30},  "occ_feeds",        240),
    (OshaLoiWorker,        {"minutes": 60},  "osha_loi",         360),
    (CmsGuidanceWorker,    {"minutes": 60},  "cms_guidance",     480),
    (IrsIrbWorker,         {"minutes": 360}, "irs_irb",          600),
    (FdaGuidanceWorker,    {"minutes": 360}, "fda_guidance",     780),
    (DojJmTitlesWorker,    {"minutes": 1440}, "doj_jm",          960),
]


_STATE_PACK_JOB_IDS = frozenset({
    "governor_scraper",
    "governor_recon",
    "governor_transition",
})


def _build_jobs() -> list[tuple[BaseWorker, IntervalTrigger, str]]:
    """Concrete (worker, trigger, job_id) triples ready for APScheduler.

    Phase-B jobs use ``IntervalTrigger`` with a ``start_date`` offset so
    each one's *first* trigger fire happens at ``now + offset`` rather
    than ``now + interval``. APScheduler also receives ``jitter`` to
    avoid alignment between recurring fires after long uptimes.

    State-pack-dependent jobs (governor_scraper, governor_recon,
    governor_transition) are skipped automatically when the commercial
    ``govmonitor_state_pack`` package is not installed.
    """
    from app.state_pack import STATE_PACK_AVAILABLE

    out: list[tuple[BaseWorker, IntervalTrigger, str]] = []
    skipped: list[str] = []
    for cls, kwargs, job_id in _JOBS:
        if not STATE_PACK_AVAILABLE and job_id in _STATE_PACK_JOB_IDS:
            skipped.append(job_id)
            continue
        out.append((cls(), IntervalTrigger(**kwargs), job_id))
    if skipped:
        logger.info(
            "Scheduler: skipping %d state-pack job(s) (state-pack not installed): %s",
            len(skipped), ", ".join(skipped),
        )
    now = datetime.utcnow()
    for cls, trigger_kwargs, job_id, offset_s in _PHASE_B_JOBS:
        kwargs = dict(trigger_kwargs)
        kwargs.setdefault("jitter", 30)
        kwargs.setdefault("start_date", now + timedelta(seconds=offset_s))
        out.append((cls(), IntervalTrigger(**kwargs), job_id))
    return out


_scheduler: AsyncIOScheduler | None = None


async def launch_scheduler() -> AsyncIOScheduler:
    """Start the scheduler and fire initial runs (non-blocking)."""
    global _scheduler  # noqa: PLW0603
    if _scheduler is not None:
        return _scheduler

    _scheduler = AsyncIOScheduler()
    jobs = _build_jobs()

    for worker, trigger, job_id in jobs:
        _scheduler.add_job(
            run_worker,
            trigger,
            args=[worker],
            id=job_id,
            replace_existing=True,
        )

    # Maintenance tasks: dead-bill sweeper (daily) + data retention
    # (weekly). Both are cron-style so they fire at predictable hours UTC,
    # NOT relative to scheduler start time. Spaced one hour apart so we
    # never sweep + retain in the same minute (the sweeper writes
    # ``status_changed_at = NOW()`` and retention reads it).
    _scheduler.add_job(
        _run_dead_bill_sweeper_job,
        CronTrigger(hour=3, minute=0),
        id="dead_bill_sweeper",
        replace_existing=True,
    )
    _scheduler.add_job(
        _run_data_retention_job,
        CronTrigger(day_of_week="sun", hour=4, minute=0),
        id="data_retention",
        replace_existing=True,
    )

    _scheduler.start()
    logger.info("APScheduler started — firing initial pull for all workers")

    for worker, _trigger, job_id in jobs:
        asyncio.create_task(_initial_run(worker, job_id))

    return _scheduler


async def _run_dead_bill_sweeper_job() -> None:
    try:
        counts = await run_dead_bill_sweeper()
        logger.info("dead_bill_sweeper done: %s", counts)
    except Exception:
        logger.exception("dead_bill_sweeper job failed")


async def _run_data_retention_job() -> None:
    try:
        deleted = await run_data_retention()
        if deleted:
            logger.info("data_retention done: %s", deleted)
        else:
            logger.info("data_retention done: nothing to archive")
    except Exception:
        logger.exception("data_retention job failed")


def shutdown_scheduler() -> None:
    global _scheduler  # noqa: PLW0603
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("APScheduler shut down")


async def start_scheduler() -> None:
    """Standalone entry-point that blocks forever (for running outside FastAPI)."""
    from app.state_pack import load_governor_overrides

    overrides = await load_governor_overrides()
    if overrides:
        logger.info("Applied %d governor overrides from database", overrides)

    await launch_scheduler()
    await asyncio.Event().wait()


async def _initial_run(worker: BaseWorker, job_id: str) -> None:
    """Run a worker once at startup with a small stagger to avoid thundering herd."""
    import random
    await asyncio.sleep(random.uniform(0.5, 5.0))
    logger.info("Initial run: %s", job_id)
    await run_worker(worker)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(start_scheduler())
