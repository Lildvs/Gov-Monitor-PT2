from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.congressional_testimony import CongressionalTestimony
from app.schemas.testimony import CongressionalTestimonyResponse

router = APIRouter(prefix="/testimony", tags=["testimony"])


@router.get("/", response_model=list[CongressionalTestimonyResponse])
async def list_congressional_testimony(
    organization_id: int | None = Query(None),
    committee: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[CongressionalTestimonyResponse]:
    query = select(CongressionalTestimony)
    if organization_id is not None:
        query = query.where(CongressionalTestimony.organization_id == organization_id)
    if committee is not None:
        query = query.where(CongressionalTestimony.committee.ilike(f"%{committee}%"))
    query = query.order_by(CongressionalTestimony.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [
        CongressionalTestimonyResponse.model_validate(row)
        for row in result.scalars().all()
    ]


@router.get("/{testimony_id}", response_model=CongressionalTestimonyResponse)
async def get_congressional_testimony(
    testimony_id: int,
    db: AsyncSession = Depends(get_db),
) -> CongressionalTestimonyResponse:
    result = await db.execute(
        select(CongressionalTestimony).where(CongressionalTestimony.id == testimony_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return CongressionalTestimonyResponse.model_validate(item)
