"""Cross-reference linking -- auto-detect and manual override."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.bill import Bill
from app.models.cross_reference import CrossReference

router = APIRouter(prefix="/cross-references", tags=["cross-references"])

BILL_NUMBER_RE = re.compile(
    r"\b(H\.?R\.?|S\.?|H\.?J\.?\s*Res\.?|S\.?J\.?\s*Res\.?|H\.?\s*Con\.?\s*Res\.?|S\.?\s*Con\.?\s*Res\.?)\s*(\d+)\b",
    re.IGNORECASE,
)


class CrossReferenceCreate(BaseModel):
    source_type: str
    source_entity_id: int
    target_type: str
    target_entity_id: int
    relationship_type: str | None = None


class CrossReferenceResponse(BaseModel):
    id: int
    source_type: str
    source_entity_id: int
    target_type: str
    target_entity_id: int
    relationship_type: str | None
    created_at: str


@router.get("/")
async def list_cross_references(
    source_type: str | None = Query(None),
    source_entity_id: int | None = Query(None),
    target_type: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    query = select(CrossReference)
    if source_type:
        query = query.where(CrossReference.source_type == source_type)
    if source_entity_id is not None:
        query = query.where(CrossReference.source_entity_id == source_entity_id)
    if target_type:
        query = query.where(CrossReference.target_type == target_type)
    query = query.order_by(CrossReference.created_at.desc()).limit(limit)

    result = await db.execute(query)
    return [
        {
            "id": cr.id,
            "source_type": cr.source_type,
            "source_entity_id": cr.source_entity_id,
            "target_type": cr.target_type,
            "target_entity_id": cr.target_entity_id,
            "relationship_type": cr.relationship_type,
            "created_at": cr.created_at.isoformat(),
        }
        for cr in result.scalars().all()
    ]


@router.post("/", status_code=201)
async def create_cross_reference(
    body: CrossReferenceCreate,
    db: AsyncSession = Depends(get_db),
) -> dict:
    cr = CrossReference(
        source_type=body.source_type,
        source_entity_id=body.source_entity_id,
        target_type=body.target_type,
        target_entity_id=body.target_entity_id,
        relationship_type=body.relationship_type,
    )
    db.add(cr)
    await db.commit()
    await db.refresh(cr)
    return {
        "id": cr.id,
        "source_type": cr.source_type,
        "source_entity_id": cr.source_entity_id,
        "target_type": cr.target_type,
        "target_entity_id": cr.target_entity_id,
        "relationship_type": cr.relationship_type,
        "created_at": cr.created_at.isoformat(),
    }


@router.delete("/{xref_id}", status_code=204)
async def delete_cross_reference(
    xref_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    result = await db.execute(select(CrossReference).where(CrossReference.id == xref_id))
    cr = result.scalar_one_or_none()
    if cr is None:
        raise HTTPException(status_code=404, detail="Cross-reference not found")
    await db.delete(cr)
    await db.commit()


@router.post("/detect")
async def detect_bill_references(
    text: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """Auto-detect bill numbers in text and return matching bills."""
    matches = BILL_NUMBER_RE.findall(text)
    if not matches:
        return []

    detected: list[dict] = []
    for prefix, number in matches:
        normalized = f"{prefix.replace('.', '').replace(' ', '').upper()} {number}"
        pattern = f"%{number}%"
        result = await db.execute(
            select(Bill.id, Bill.bill_number, Bill.title).where(
                Bill.bill_number.ilike(pattern)
            ).limit(5)
        )
        for row in result.all():
            detected.append({
                "matched_text": f"{prefix}{number}",
                "bill_id": row[0],
                "bill_number": row[1],
                "bill_title": row[2],
            })

    return detected
