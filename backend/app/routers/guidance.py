from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.guidance_document import GuidanceDocument
from app.schemas.guidance_document import GuidanceDocumentResponse

router = APIRouter(prefix="/guidance", tags=["guidance"])


@router.get("/", response_model=list[GuidanceDocumentResponse])
async def list_guidance_documents(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    category: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[GuidanceDocumentResponse]:
    query = select(GuidanceDocument)
    if jurisdiction_id is not None:
        query = query.where(GuidanceDocument.jurisdiction_id == jurisdiction_id)
    if organization_id is not None:
        query = query.where(GuidanceDocument.organization_id == organization_id)
    if category is not None:
        query = query.where(GuidanceDocument.category == category)
    query = query.order_by(GuidanceDocument.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [GuidanceDocumentResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{doc_id}", response_model=GuidanceDocumentResponse)
async def get_guidance_document(
    doc_id: int,
    db: AsyncSession = Depends(get_db),
) -> GuidanceDocumentResponse:
    result = await db.execute(
        select(GuidanceDocument).where(GuidanceDocument.id == doc_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return GuidanceDocumentResponse.model_validate(item)
