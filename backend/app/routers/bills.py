from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.bill import Bill, BillSponsor
from app.schemas.bill import BillActionResponse, BillDetailResponse, BillResponse, BillSponsorResponse

router = APIRouter(prefix="/bills", tags=["bills"])


@router.get("/", response_model=list[BillResponse])
async def list_bills(
    jurisdiction_id: int | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[BillResponse]:
    query = select(Bill)
    if jurisdiction_id is not None:
        query = query.where(Bill.jurisdiction_id == jurisdiction_id)
    if status is not None:
        query = query.where(Bill.status == status)
    query = query.order_by(Bill.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [BillResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{bill_id}", response_model=BillDetailResponse)
async def get_bill(bill_id: int, db: AsyncSession = Depends(get_db)) -> BillDetailResponse:
    result = await db.execute(
        select(Bill)
        .options(
            selectinload(Bill.actions),
            selectinload(Bill.sponsors).selectinload(BillSponsor.official),
        )
        .where(Bill.id == bill_id),
    )
    bill = result.scalar_one_or_none()
    if bill is None:
        raise HTTPException(status_code=404, detail="Not found")
    base = BillResponse.model_validate(bill)
    return BillDetailResponse(
        **base.model_dump(),
        actions=[BillActionResponse.model_validate(a) for a in bill.actions],
        sponsors=[BillSponsorResponse.model_validate(s) for s in bill.sponsors],
    )
