from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.contract_award import ContractAward
from app.schemas.contract_award import ContractAwardResponse

router = APIRouter(prefix="/contracts", tags=["contracts"])


@router.get("/", response_model=list[ContractAwardResponse])
async def list_contract_awards(
    organization_id: int | None = Query(None),
    vendor: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[ContractAwardResponse]:
    query = select(ContractAward)
    if organization_id is not None:
        query = query.where(ContractAward.organization_id == organization_id)
    if vendor is not None:
        query = query.where(ContractAward.vendor.ilike(f"%{vendor}%"))
    query = query.order_by(ContractAward.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [ContractAwardResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{contract_id}", response_model=ContractAwardResponse)
async def get_contract_award(
    contract_id: int,
    db: AsyncSession = Depends(get_db),
) -> ContractAwardResponse:
    result = await db.execute(
        select(ContractAward).where(ContractAward.id == contract_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return ContractAwardResponse.model_validate(item)
