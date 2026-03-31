"""Worker health monitoring endpoint."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.data_source import DataSourceStatus

router = APIRouter(prefix="/worker-health", tags=["worker-health"])


@router.get("/")
async def get_worker_health(
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    result = await db.execute(
        select(DataSourceStatus).order_by(DataSourceStatus.source_name)
    )
    rows = result.scalars().all()
    now = datetime.utcnow()

    return [
        {
            "source_name": row.source_name,
            "status": row.status,
            "last_poll_at": row.last_poll_at.isoformat() if row.last_poll_at else None,
            "last_success_at": row.last_success_at.isoformat() if row.last_success_at else None,
            "records_fetched": row.records_fetched,
            "error_count": row.error_count,
            "minutes_since_poll": int((now - row.last_poll_at).total_seconds() / 60) if row.last_poll_at else None,
            "minutes_since_success": int((now - row.last_success_at).total_seconds() / 60) if row.last_success_at else None,
            "is_stale": _is_stale(row),
        }
        for row in rows
    ]


def _is_stale(row: DataSourceStatus) -> bool:
    if not row.last_success_at:
        return True
    now = datetime.utcnow()
    elapsed = (now - row.last_success_at).total_seconds() / 3600
    stale_thresholds: dict[str, float] = {
        "org_registry": 336,
        "openstates": 48,
        "legiscan": 2,
        "congress_gov": 0.5,
        "federal_register": 0.5,
        "military_press": 3,
        "regulations_gov": 1,
        "courtlistener": 2,
        "cspan": 3,
        "guidance_scraper": 6,
        "rss_harvester": 2,
        "military_directives": 12,
        "sam_contracts": 6,
        "intel_community": 6,
        "testimony": 6,
        "foia_releases": 12,
    }
    threshold = stale_thresholds.get(row.source_name, 6)
    return elapsed > threshold
