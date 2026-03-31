from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.judicial_decision import JudicialDecision
from app.schemas.judicial_decision import JudicialDecisionResponse

router = APIRouter(prefix="/judicial", tags=["judicial"])


@router.get("/", response_model=list[JudicialDecisionResponse])
async def list_judicial_decisions(
    jurisdiction_id: int | None = Query(None),
    court: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[JudicialDecisionResponse]:
    query = select(JudicialDecision)
    if jurisdiction_id is not None:
        query = query.where(JudicialDecision.jurisdiction_id == jurisdiction_id)
    if court is not None:
        query = query.where(JudicialDecision.court == court)
    query = query.order_by(JudicialDecision.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [JudicialDecisionResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{decision_id}", response_model=JudicialDecisionResponse)
async def get_judicial_decision(
    decision_id: int,
    db: AsyncSession = Depends(get_db),
) -> JudicialDecisionResponse:
    result = await db.execute(
        select(JudicialDecision).where(JudicialDecision.id == decision_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return JudicialDecisionResponse.model_validate(item)
