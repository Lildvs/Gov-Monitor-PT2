from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.press_event import PressEvent
from app.schemas.press_event import PressEventResponse

router = APIRouter(prefix="/media", tags=["media"])


@router.get("/", response_model=list[PressEventResponse])
async def list_press_events(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    event_type: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[PressEventResponse]:
    query = select(PressEvent)
    if jurisdiction_id is not None:
        query = query.where(PressEvent.jurisdiction_id == jurisdiction_id)
    if organization_id is not None:
        query = query.where(PressEvent.organization_id == organization_id)
    if event_type is not None:
        query = query.where(PressEvent.event_type == event_type)
    query = query.order_by(PressEvent.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [PressEventResponse.model_validate(row) for row in result.scalars().all()]
