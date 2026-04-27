from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.interview import Interview
from app.schemas.interview import InterviewResponse

router = APIRouter(prefix="/interviews", tags=["interviews"])


class InterviewCountResponse(BaseModel):
    total: int


def _apply_filters(
    query,
    *,
    jurisdiction_id: int | None,
    organization_id: int | None,
    source: str | None,
):
    if jurisdiction_id is not None:
        query = query.where(Interview.jurisdiction_id == jurisdiction_id)
    if organization_id is not None:
        query = query.where(Interview.organization_id == organization_id)
    if source is not None:
        query = query.where(Interview.source == source)
    return query


@router.get("/", response_model=list[InterviewResponse])
async def list_interviews(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    source: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[InterviewResponse]:
    query = _apply_filters(
        select(Interview),
        jurisdiction_id=jurisdiction_id,
        organization_id=organization_id,
        source=source,
    )
    # Newest first: prefer real interview date, fall back to insertion id
    # (the latter handles rows where ``interview_date`` is NULL).
    query = (
        query.order_by(
            Interview.interview_date.desc().nullslast(),
            Interview.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(query)
    return [InterviewResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/count", response_model=InterviewCountResponse)
async def count_interviews(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    source: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> InterviewCountResponse:
    query = _apply_filters(
        select(func.count()).select_from(Interview),
        jurisdiction_id=jurisdiction_id,
        organization_id=organization_id,
        source=source,
    )
    total = (await db.execute(query)).scalar_one()
    return InterviewCountResponse(total=int(total))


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
