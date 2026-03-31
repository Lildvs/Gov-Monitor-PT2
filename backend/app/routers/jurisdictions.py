from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.jurisdiction import Jurisdiction
from app.schemas.jurisdiction import JurisdictionResponse

router = APIRouter(prefix="/jurisdictions", tags=["jurisdictions"])


@router.get("/", response_model=list[JurisdictionResponse])
async def list_jurisdictions(
    db: AsyncSession = Depends(get_db),
) -> list[JurisdictionResponse]:
    result = await db.execute(select(Jurisdiction).order_by(Jurisdiction.id.asc()))
    return [JurisdictionResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{jurisdiction_id}", response_model=JurisdictionResponse)
async def get_jurisdiction(
    jurisdiction_id: int,
    db: AsyncSession = Depends(get_db),
) -> JurisdictionResponse:
    result = await db.execute(
        select(Jurisdiction).where(Jurisdiction.id == jurisdiction_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return JurisdictionResponse.model_validate(item)
