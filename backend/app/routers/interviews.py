from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.interview import Interview
from app.schemas.interview import InterviewResponse

router = APIRouter(prefix="/interviews", tags=["interviews"])


@router.get("/", response_model=list[InterviewResponse])
async def list_interviews(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    source: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[InterviewResponse]:
    query = select(Interview)
    if jurisdiction_id is not None:
        query = query.where(Interview.jurisdiction_id == jurisdiction_id)
    if organization_id is not None:
        query = query.where(Interview.organization_id == organization_id)
    if source is not None:
        query = query.where(Interview.source == source)
    query = query.order_by(Interview.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [InterviewResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{interview_id}", response_model=InterviewResponse)
async def get_interview(
    interview_id: int,
    db: AsyncSession = Depends(get_db),
) -> InterviewResponse:
    result = await db.execute(select(Interview).where(Interview.id == interview_id))
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return InterviewResponse.model_validate(item)
