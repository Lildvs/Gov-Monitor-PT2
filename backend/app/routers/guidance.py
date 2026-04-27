from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.database import get_db
from app.models.guidance_document import GuidanceDocument
from app.models.jurisdiction import Jurisdiction
from app.schemas.guidance_document import GuidanceDocumentResponse

router = APIRouter(prefix="/guidance", tags=["guidance"])

ALLOWED_SCOPES = {"federal", "states", "all"}


def _apply_scope(query: Select, scope: str | None) -> Select:
    """Apply jurisdictional scope filter to a guidance query.

    - "federal": only rows whose jurisdiction has abbreviation == "US".
    - "states":  exclude federal rows.
    - "all" / None: no scope filter applied.
    """
    if scope is None or scope == "all":
        return query
    query = query.join(
        Jurisdiction,
        GuidanceDocument.jurisdiction_id == Jurisdiction.id,
    )
    if scope == "federal":
        return query.where(Jurisdiction.abbreviation == "US")
    if scope == "states":
        return query.where(Jurisdiction.abbreviation != "US")
    return query


@router.get("/", response_model=list[GuidanceDocumentResponse])
async def list_guidance_documents(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    category: str | None = Query(None),
    status: str | None = Query(None),
    scope: str | None = Query(None, pattern="^(federal|states|all)$"),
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
    if status is not None:
        query = query.where(GuidanceDocument.status == status)
    query = _apply_scope(query, scope)
    query = (
        query
        .order_by(
            GuidanceDocument.effective_date.desc().nullslast(),
            GuidanceDocument.created_at.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(query)
    return [GuidanceDocumentResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/count")
async def count_guidance_documents(
    jurisdiction_id: int | None = Query(None),
    organization_id: int | None = Query(None),
    category: str | None = Query(None),
    status: str | None = Query(None),
    scope: str | None = Query(None, pattern="^(federal|states|all)$"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    query = select(func.count(GuidanceDocument.id))
    if jurisdiction_id is not None:
        query = query.where(GuidanceDocument.jurisdiction_id == jurisdiction_id)
    if organization_id is not None:
        query = query.where(GuidanceDocument.organization_id == organization_id)
    if category is not None:
        query = query.where(GuidanceDocument.category == category)
    if status is not None:
        query = query.where(GuidanceDocument.status == status)
    query = _apply_scope(query, scope)
    result = await db.execute(query)
    return {"total": result.scalar_one()}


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
