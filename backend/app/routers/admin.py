from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime

import redis.asyncio as aioredis
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.models.data_source import DataSourceStatus
from app.models.executive_order import ExecutiveOrder
from app.models.governor_override import GovernorOverride
from app.models.press_event import PressEvent
from app.state_pack import (
    STATE_CONFIGS,
    STATE_PACK_AVAILABLE,
    STATE_PACK_VERSION,
    GovernorTerm,
)
from app.workers.scheduler import _JOBS, _STATE_PACK_JOB_IDS, run_worker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

_STATE_PACK_INSTALL_URL = (
    "https://github.com/Lildvs/Gov-Monitor-PT2/blob/main/COMMERCIAL.md"
)


def _require_state_pack() -> None:
    """Raise 503 with install pointer when the commercial state-pack is missing."""
    if not STATE_PACK_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "state_pack_not_installed",
                "message": (
                    "This endpoint requires the commercial govmonitor-state-pack. "
                    "The public framework is running in federal-only mode."
                ),
                "install_url": _STATE_PACK_INSTALL_URL,
            },
        )


class StatePackStatusResponse(BaseModel):
    available: bool
    version: str | None
    state_count: int
    install_url: str


@router.get("/state-pack/status", response_model=StatePackStatusResponse)
async def state_pack_status() -> StatePackStatusResponse:
    """Return state-pack availability for client-side feature gating."""
    return StatePackStatusResponse(
        available=STATE_PACK_AVAILABLE,
        version=STATE_PACK_VERSION,
        state_count=len(STATE_CONFIGS),
        install_url=_STATE_PACK_INSTALL_URL,
    )


class GovernorConfirmRequest(BaseModel):
    state_abbr: str
    governor_full_name: str
    start_date: str


class GovernorConfirmResponse(BaseModel):
    status: str
    state: str
    governor: str
    records_relabeled: int


@router.post("/governor-confirm", response_model=GovernorConfirmResponse)
async def confirm_governor(body: GovernorConfirmRequest):
    _require_state_pack()
    abbr = body.state_abbr.upper()
    config = STATE_CONFIGS.get(abbr)
    if config is None:
        raise HTTPException(404, f"No scraper config for state {abbr}")

    try:
        start = date.fromisoformat(body.start_date)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid date format: {body.start_date}") from exc

    new_term = GovernorTerm(
        name=body.governor_full_name,
        start_date=body.start_date,
        end_date=None,
        confirmed=True,
    )

    already_present = any(
        t.name == body.governor_full_name and t.start_date == body.start_date
        for t in config.governor_history
    )
    if not already_present:
        prev = config.governor_history[-1] if config.governor_history else None
        if prev and prev.end is not None and start > prev.end:
            idx = config.governor_history.index(prev)
            config.governor_history[idx] = GovernorTerm(
                name=prev.name,
                start_date=prev.start_date,
                end_date=prev.end_date,
                confirmed=prev.confirmed,
            )
        config.governor_history.append(new_term)
        config.governor_history.sort(key=lambda t: t.start)

    relabeled = 0
    async with async_session() as db:
        existing_override = await db.execute(
            select(GovernorOverride).where(
                GovernorOverride.state_abbr == abbr,
                GovernorOverride.governor_name == body.governor_full_name,
                GovernorOverride.start_date == body.start_date,
            ),
        )
        if existing_override.scalar_one_or_none() is None:
            db.add(GovernorOverride(
                state_abbr=abbr,
                governor_name=body.governor_full_name,
                start_date=body.start_date,
                end_date=None,
                confirmed=True,
            ))
            logger.info(
                "Creating governor override: %s -> %s (from %s)",
                abbr, body.governor_full_name, body.start_date,
            )
        else:
            logger.info(
                "Governor override already exists: %s -> %s (from %s)",
                abbr, body.governor_full_name, body.start_date,
            )

        old_governor = config.governor_history[-2].name if len(config.governor_history) >= 2 else None
        unknown_pattern = "Unknown (post-%"

        press_result = await db.execute(
            select(PressEvent).where(
                PressEvent.source_id.like(f"gov_scraper:{abbr}:%"),
                PressEvent.governor_label.like(unknown_pattern),
            ),
        )
        for row in press_result.scalars():
            pub_date = row.published_at.date() if row.published_at else start
            row.governor_label = config.governor_for_date(pub_date)
            relabeled += 1

        if old_governor:
            stale_press = await db.execute(
                select(PressEvent).where(
                    PressEvent.source_id.like(f"gov_scraper:{abbr}:%"),
                    PressEvent.governor_label == old_governor,
                    PressEvent.published_at >= datetime(start.year, start.month, start.day),
                ),
            )
            for row in stale_press.scalars():
                pub_date = row.published_at.date() if row.published_at else start
                row.governor_label = config.governor_for_date(pub_date)
                relabeled += 1

        eo_result = await db.execute(
            select(ExecutiveOrder).where(
                ExecutiveOrder.source_id.like(f"gov_scraper:{abbr}:%"),
                ExecutiveOrder.governor_label.like(unknown_pattern),
            ),
        )
        for row in eo_result.scalars():
            sign_date = row.signing_date.date() if row.signing_date else start
            row.governor_label = config.governor_for_date(sign_date)
            relabeled += 1

        if old_governor:
            stale_eos = await db.execute(
                select(ExecutiveOrder).where(
                    ExecutiveOrder.source_id.like(f"gov_scraper:{abbr}:%"),
                    ExecutiveOrder.governor_label == old_governor,
                    ExecutiveOrder.signing_date >= datetime(start.year, start.month, start.day),
                ),
            )
            for row in stale_eos.scalars():
                sign_date = row.signing_date.date() if row.signing_date else start
                row.governor_label = config.governor_for_date(sign_date)
                relabeled += 1

        source_name = f"governor_scraper:{abbr}"
        status_result = await db.execute(
            select(DataSourceStatus)
            .where(DataSourceStatus.source_name == source_name),
        )
        status_row = status_result.scalar_one_or_none()
        if status_row:
            status_row.pending_governor_name = None
            status_row.pending_governor_count = 0
            status_row.term_ended_at = None

        await db.commit()

    try:
        payload = json.dumps({
            "type": "governor_confirmed",
            "state": abbr,
            "governor": body.governor_full_name,
            "relabeled": relabeled,
        })
        async with aioredis.from_url(settings.redis_url) as client:
            await client.publish("govdashboard:ws", payload)
    except Exception:
        logger.warning("Failed to broadcast governor_confirmed", exc_info=True)

    return GovernorConfirmResponse(
        status="confirmed",
        state=abbr,
        governor=body.governor_full_name,
        records_relabeled=relabeled,
    )


class TriggerUpdateResponse(BaseModel):
    status: str
    workers_launched: int
    worker_ids: list[str]


async def _run_worker_cycles(worker, cycles: int) -> None:
    """Run a worker's poll() the given number of times sequentially."""
    for i in range(cycles):
        logger.info(
            "Worker %s: rotation cycle %d/%d",
            worker.get_source_name(), i + 1, cycles,
        )
        await run_worker(worker)


async def _coordinate_full_update(workers: list[tuple]) -> None:
    """Run all workers concurrently; rotation workers loop through all cycles.

    When every worker finishes, broadcast 'update_complete' via Redis.
    """
    tasks = []
    for worker, cycles, job_id in workers:
        tasks.append(asyncio.create_task(_run_worker_cycles(worker, cycles)))

    results = await asyncio.gather(*tasks, return_exceptions=True)

    for (_, _, job_id), result in zip(workers, results):
        if isinstance(result, Exception):
            logger.error("Worker %s failed during full update: %s", job_id, result)

    try:
        payload = json.dumps({"type": "update_complete"})
        async with aioredis.from_url(settings.redis_url) as client:
            await client.publish("govdashboard:ws", payload)
        logger.info("Full update complete — broadcast sent")
    except Exception:
        logger.warning("Failed to broadcast update_complete", exc_info=True)


@router.post("/trigger-update", response_model=TriggerUpdateResponse)
async def trigger_update():
    """Fire every registered worker, looping rotation workers through all states."""
    worker_specs: list[tuple] = []
    launched: list[str] = []

    for cls, _interval_kwargs, job_id in _JOBS:
        if not STATE_PACK_AVAILABLE and job_id in _STATE_PACK_JOB_IDS:
            continue
        worker = cls()
        cycles = worker.rotation_cycles
        worker_specs.append((worker, cycles, job_id))
        launched.append(job_id)
        logger.info(
            "Manual trigger: queued %s (%d cycle%s)",
            job_id, cycles, "s" if cycles > 1 else "",
        )

    asyncio.create_task(_coordinate_full_update(worker_specs))

    return TriggerUpdateResponse(
        status="triggered",
        workers_launched=len(launched),
        worker_ids=launched,
    )
