from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.regulatory_action import RegulatoryAction
from app.schemas.regulatory_action import RegulatoryActionResponse

router = APIRouter(prefix="/regulatory", tags=["regulatory"])


@router.get("/", response_model=list[RegulatoryActionResponse])
async def list_regulatory_actions(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[RegulatoryActionResponse]:
    query = select(RegulatoryAction)
    if jurisdiction_id is not None:
        query = query.where(RegulatoryAction.jurisdiction_id == jurisdiction_id)
    if organization_id is not None:
        query = query.where(RegulatoryAction.organization_id == organization_id)
    if status is not None:
        query = query.where(RegulatoryAction.status == status)
    query = query.order_by(RegulatoryAction.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [RegulatoryActionResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{action_id}", response_model=RegulatoryActionResponse)
async def get_regulatory_action(
    action_id: int,
    db: AsyncSession = Depends(get_db),
) -> RegulatoryActionResponse:
    result = await db.execute(
        select(RegulatoryAction).where(RegulatoryAction.id == action_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return RegulatoryActionResponse.model_validate(item)
