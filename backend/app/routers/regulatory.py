from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.sql import Select

from app.database import get_db
from app.models.jurisdiction import Jurisdiction
from app.models.regulatory_action import RegulatoryAction
from app.schemas.regulatory_action import RegulatoryActionResponse

router = APIRouter(prefix="/regulatory", tags=["regulatory"])


def _to_response(ra: RegulatoryAction) -> RegulatoryActionResponse:
    data = RegulatoryActionResponse.model_validate(ra)
    if ra.jurisdiction is not None:
        data.jurisdiction_abbreviation = ra.jurisdiction.abbreviation
    return data


def _apply_scope(query: Select, scope: str | None) -> Select:
    """Apply jurisdictional scope filter to a regulatory query.

    - "federal": only rows whose jurisdiction has abbreviation == "US".
    - "states":  exclude federal rows.
    - "all" / None: no scope filter applied.
    """
    if scope is None or scope == "all":
        return query
    query = query.join(
        Jurisdiction,
        RegulatoryAction.jurisdiction_id == Jurisdiction.id,
    )
    if scope == "federal":
        return query.where(Jurisdiction.abbreviation == "US")
    if scope == "states":
        return query.where(Jurisdiction.abbreviation != "US")
    return query


@router.get("/", response_model=list[RegulatoryActionResponse])
async def list_regulatory_actions(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    status: str | None = Query(None),
    scope: str | None = Query(None, pattern="^(federal|states|all)$"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[RegulatoryActionResponse]:
    query = (
        select(RegulatoryAction)
        .options(selectinload(RegulatoryAction.jurisdiction))
    )
    if jurisdiction_id is not None:
        query = query.where(RegulatoryAction.jurisdiction_id == jurisdiction_id)
    if organization_id is not None:
        query = query.where(RegulatoryAction.organization_id == organization_id)
    if status is not None:
        query = query.where(RegulatoryAction.status == status)
    query = _apply_scope(query, scope)
    query = (
        query
        .order_by(RegulatoryAction.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(query)
    return [_to_response(row) for row in result.scalars().all()]


@router.get("/count")
async def count_regulatory_actions(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    status: str | None = Query(None),
    scope: str | None = Query(None, pattern="^(federal|states|all)$"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    query = select(func.count(RegulatoryAction.id))
    if jurisdiction_id is not None:
        query = query.where(RegulatoryAction.jurisdiction_id == jurisdiction_id)
    if organization_id is not None:
        query = query.where(RegulatoryAction.organization_id == organization_id)
    if status is not None:
        query = query.where(RegulatoryAction.status == status)
    query = _apply_scope(query, scope)
    result = await db.execute(query)
    return {"total": result.scalar_one()}


@router.get("/{action_id}", response_model=RegulatoryActionResponse)
async def get_regulatory_action(
    action_id: int,
    db: AsyncSession = Depends(get_db),
) -> RegulatoryActionResponse:
    result = await db.execute(
        select(RegulatoryAction)
        .options(selectinload(RegulatoryAction.jurisdiction))
        .where(RegulatoryAction.id == action_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return _to_response(item)
