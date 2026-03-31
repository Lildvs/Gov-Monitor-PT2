from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime

import redis.asyncio as aioredis
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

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
]


def _build_jobs() -> list[tuple[BaseWorker, IntervalTrigger, str]]:
    return [
        (cls(), IntervalTrigger(**kwargs), job_id)
        for cls, kwargs, job_id in _JOBS
    ]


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

    _scheduler.start()
    logger.info("APScheduler started — firing initial pull for all workers")

    for worker, _trigger, job_id in jobs:
        asyncio.create_task(_initial_run(worker, job_id))

    return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler  # noqa: PLW0603
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("APScheduler shut down")


async def start_scheduler() -> None:
    """Standalone entry-point that blocks forever (for running outside FastAPI)."""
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
