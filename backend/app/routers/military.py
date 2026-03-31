from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.military_directive import MilitaryDirective
from app.models.personnel_action import PersonnelAction
from app.schemas.military import MilitaryDirectiveResponse, PersonnelActionResponse

router = APIRouter(prefix="/military", tags=["military"])


@router.get("/directives", response_model=list[MilitaryDirectiveResponse])
async def list_military_directives(
    organization_id: int | None = Query(None),
    directive_type: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[MilitaryDirectiveResponse]:
    query = select(MilitaryDirective)
    if organization_id is not None:
        query = query.where(MilitaryDirective.organization_id == organization_id)
    if directive_type is not None:
        query = query.where(MilitaryDirective.directive_type == directive_type)
    query = query.order_by(MilitaryDirective.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [MilitaryDirectiveResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/directives/{directive_id}", response_model=MilitaryDirectiveResponse)
async def get_military_directive(
    directive_id: int,
    db: AsyncSession = Depends(get_db),
) -> MilitaryDirectiveResponse:
    result = await db.execute(
        select(MilitaryDirective).where(MilitaryDirective.id == directive_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return MilitaryDirectiveResponse.model_validate(item)


@router.get("/personnel", response_model=list[PersonnelActionResponse])
async def list_personnel_actions(
    organization_id: int | None = Query(None),
    action_type: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[PersonnelActionResponse]:
    query = select(PersonnelAction)
    if organization_id is not None:
        query = query.where(PersonnelAction.organization_id == organization_id)
    if action_type is not None:
        query = query.where(PersonnelAction.action_type == action_type)
    query = query.order_by(PersonnelAction.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [PersonnelActionResponse.model_validate(row) for row in result.scalars().all()]
