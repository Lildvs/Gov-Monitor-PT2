from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.bill import Bill
from app.models.executive_order import ExecutiveOrder
from app.models.guidance_document import GuidanceDocument
from app.models.interview import Interview
from app.models.judicial_decision import JudicialDecision
from app.models.jurisdiction import Jurisdiction
from app.models.organization import Organization
from app.models.press_event import PressEvent
from app.models.regulatory_action import RegulatoryAction
from app.schemas.stats import JurisdictionActivityCounts, StatsResponse, WindowCounts

router = APIRouter(prefix="/stats", tags=["stats"])


async def _count_since(db: AsyncSession, model, since: datetime) -> int:
    result = await db.execute(
        select(func.count()).select_from(model).where(model.created_at >= since),
    )
    return int(result.scalar_one())


async def _count_for_jurisdiction(
    db: AsyncSession, model, jurisdiction_id: int,
) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(model)
        .where(model.jurisdiction_id == jurisdiction_id),
    )
    return int(result.scalar_one())


@router.get("/", response_model=StatsResponse)
async def get_stats(db: AsyncSession = Depends(get_db)) -> StatsResponse:
    now = datetime.utcnow()
    week_ago = now - timedelta(days=7)
    month_ago = now - timedelta(days=30)
    quarter_ago = now - timedelta(days=90)

    models = [
        Bill,
        ExecutiveOrder,
        RegulatoryAction,
        GuidanceDocument,
        JudicialDecision,
        PressEvent,
        Interview,
        Jurisdiction,
        Organization,
    ]

    counts: list[WindowCounts] = []
    for model in models:
        w = await _count_since(db, model, week_ago)
        m = await _count_since(db, model, month_ago)
        q = await _count_since(db, model, quarter_ago)
        counts.append(
            WindowCounts(last_7_days=w, last_30_days=m, last_90_days=q),
        )

    return StatsResponse(
        bills=counts[0],
        executive_orders=counts[1],
        regulatory_actions=counts[2],
        guidance_documents=counts[3],
        judicial_decisions=counts[4],
        press_events=counts[5],
        interviews=counts[6],
        jurisdictions=counts[7],
        organizations=counts[8],
    )


async def _count_for_jurisdiction_or_null(
    db: AsyncSession, model, jurisdiction_id: int, include_null: bool,
) -> int:
    """Count records for a jurisdiction. If include_null, also count NULL jurisdiction records."""
    stmt = (
        select(func.count())
        .select_from(model)
        .where(model.jurisdiction_id == jurisdiction_id)
    )
    result = await db.execute(stmt)
    count = int(result.scalar_one())

    if include_null and hasattr(model, "jurisdiction_id"):
        null_stmt = (
            select(func.count())
            .select_from(model)
            .where(model.jurisdiction_id.is_(None))
        )
        null_result = await db.execute(null_stmt)
        count += int(null_result.scalar_one())

    return count


@router.get(
    "/by-jurisdiction",
    response_model=list[JurisdictionActivityCounts],
)
async def get_stats_by_jurisdiction(
    db: AsyncSession = Depends(get_db),
) -> list[JurisdictionActivityCounts]:
    """Return activity counts per jurisdiction for map choropleth and state panels."""
    result = await db.execute(
        select(Jurisdiction).order_by(Jurisdiction.id.asc()),
    )
    jurisdictions = result.scalars().all()

    jurisdiction_models: list[tuple[type, str, bool]] = [
        (Bill, "bills", False),
        (ExecutiveOrder, "executive_orders", False),
        (RegulatoryAction, "regulatory_actions", False),
        (JudicialDecision, "judicial_decisions", False),
        (PressEvent, "press_events", True),
        (Interview, "interviews", True),
        (GuidanceDocument, "guidance_documents", False),
    ]

    out: list[JurisdictionActivityCounts] = []
    for jur in jurisdictions:
        is_federal = jur.abbreviation == "US"
        counts: dict[str, int] = {}
        total = 0
        for model, key, has_nullable_fk in jurisdiction_models:
            include_null = is_federal and has_nullable_fk
            c = await _count_for_jurisdiction_or_null(
                db, model, jur.id, include_null,
            )
            counts[key] = c
            total += c

        out.append(
            JurisdictionActivityCounts(
                jurisdiction_id=jur.id,
                name=jur.name,
                abbreviation=jur.abbreviation,
                total=total,
                **counts,
            ),
        )

    return out
