from __future__ import annotations

import logging

import redis.asyncio as redis
from fastapi import APIRouter, Depends
from sqlalchemy import literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.schemas.health import HealthResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/", response_model=HealthResponse)
async def health(db: AsyncSession = Depends(get_db)) -> HealthResponse:
    database = "error"
    redis_status = "error"

    try:
        await db.execute(select(literal(1)))
        database = "ok"
    except Exception as exc:
        logger.warning("health DB check failed: %s", exc)
        database = "error"

    try:
        async with redis.from_url(settings.redis_url, decode_responses=True) as client:
            await client.ping()
        redis_status = "ok"
    except Exception as exc:
        logger.warning("health Redis check failed: %s", exc)
        redis_status = "error"

    return HealthResponse(database=database, redis=redis_status)
