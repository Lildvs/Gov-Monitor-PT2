from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.organization import Organization
from app.schemas.organization import OrganizationResponse, OrganizationTreeResponse

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.get("/", response_model=list[OrganizationResponse])
async def list_organizations(
    org_type: str | None = Query(None),
    parent_id: int | None = Query(None),
    is_active: bool | None = Query(None),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[OrganizationResponse]:
    query = select(Organization)
    if org_type is not None:
        query = query.where(Organization.org_type == org_type)
    if parent_id is not None:
        query = query.where(Organization.parent_id == parent_id)
    if is_active is not None:
        query = query.where(Organization.is_active == is_active)
    query = query.order_by(Organization.id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    return [OrganizationResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{org_id}/tree", response_model=OrganizationTreeResponse)
async def get_organization_tree(
    org_id: int,
    db: AsyncSession = Depends(get_db),
) -> OrganizationTreeResponse:
    org_result = await db.execute(select(Organization).where(Organization.id == org_id))
    org = org_result.scalar_one_or_none()
    if org is None:
        raise HTTPException(status_code=404, detail="Not found")

    children_result = await db.execute(
        select(Organization)
        .where(Organization.parent_id == org_id)
        .order_by(Organization.id.asc()),
    )
    children = [OrganizationResponse.model_validate(c) for c in children_result.scalars().all()]
    base = OrganizationResponse.model_validate(org)
    return OrganizationTreeResponse(**base.model_dump(), children=children)


@router.get("/{org_id}", response_model=OrganizationResponse)
async def get_organization(
    org_id: int,
    db: AsyncSession = Depends(get_db),
) -> OrganizationResponse:
    result = await db.execute(select(Organization).where(Organization.id == org_id))
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return OrganizationResponse.model_validate(item)
