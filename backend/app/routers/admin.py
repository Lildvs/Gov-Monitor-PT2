from __future__ import annotations

import json
import logging
from datetime import date, datetime

import redis.asyncio as aioredis
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update

from app.config import settings
from app.database import async_session
from app.models.data_source import DataSourceStatus
from app.models.executive_order import ExecutiveOrder
from app.models.press_event import PressEvent
from app.workers.governor_configs import STATE_CONFIGS, GovernorTerm

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])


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
    config.governor_history.append(new_term)

    relabeled = 0
    async with async_session() as db:
        unknown_pattern = "Unknown (post-%"
        press_result = await db.execute(
            select(PressEvent)
            .where(
                PressEvent.source_id.like(f"gov_scraper:{abbr}:%"),
                PressEvent.governor_label.like(unknown_pattern),
            ),
        )
        for row in press_result.scalars():
            pub_date = row.published_at.date() if row.published_at else start
            row.governor_label = config.governor_for_date(pub_date)
            relabeled += 1

        eo_result = await db.execute(
            select(ExecutiveOrder)
            .where(
                ExecutiveOrder.source_id.like(f"gov_scraper:{abbr}:%"),
                ExecutiveOrder.governor_label.like(unknown_pattern),
            ),
        )
        for row in eo_result.scalars():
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
