from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.executive_order import ExecutiveOrder
from app.schemas.executive_order import ExecutiveOrderResponse

router = APIRouter(prefix="/executive-orders", tags=["executive_orders"])


@router.get("/", response_model=list[ExecutiveOrderResponse])
async def list_executive_orders(
    jurisdiction_id: int | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[ExecutiveOrderResponse]:
    query = select(ExecutiveOrder)
    if jurisdiction_id is not None:
        query = query.where(ExecutiveOrder.jurisdiction_id == jurisdiction_id)
    if status is not None:
        query = query.where(ExecutiveOrder.status == status)
    query = query.order_by(ExecutiveOrder.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [ExecutiveOrderResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{eo_id}", response_model=ExecutiveOrderResponse)
async def get_executive_order(
    eo_id: int,
    db: AsyncSession = Depends(get_db),
) -> ExecutiveOrderResponse:
    result = await db.execute(select(ExecutiveOrder).where(ExecutiveOrder.id == eo_id))
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return ExecutiveOrderResponse.model_validate(item)
