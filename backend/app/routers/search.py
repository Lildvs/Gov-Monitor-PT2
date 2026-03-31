"""Full-text search across all data types using PostgreSQL tsvector or SQLite LIKE fallback."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.bill import Bill
from app.models.executive_order import ExecutiveOrder
from app.models.regulatory_action import RegulatoryAction
from app.models.judicial_decision import JudicialDecision
from app.models.press_event import PressEvent
from app.models.interview import Interview
from app.models.guidance_document import GuidanceDocument
from app.models.military_directive import MilitaryDirective
from app.models.contract_award import ContractAward
from app.models.congressional_testimony import CongressionalTestimony

router = APIRouter(prefix="/search", tags=["search"])


@router.get("/")
async def search(
    q: str = Query(..., min_length=1, max_length=500),
    types: str | None = Query(None, description="Comma-separated: bill,eo,regulatory,judicial,press,interview,guidance,directive,contract,testimony"),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    if not q.strip():
        return []

    pattern = f"%{q}%"
    allowed_types = set(types.split(",")) if types else None
    results: list[dict] = []

    searches: list[tuple[str, object]] = []

    if not allowed_types or "bill" in allowed_types:
        searches.append(("bill", select(Bill.id, Bill.title, Bill.bill_number, Bill.status, Bill.created_at).where(
            or_(Bill.title.ilike(pattern), Bill.summary.ilike(pattern), Bill.bill_number.ilike(pattern))
        ).order_by(Bill.created_at.desc()).limit(limit)))

    if not allowed_types or "eo" in allowed_types:
        searches.append(("executive_order", select(ExecutiveOrder.id, ExecutiveOrder.title, ExecutiveOrder.order_number, ExecutiveOrder.status, ExecutiveOrder.created_at).where(
            or_(ExecutiveOrder.title.ilike(pattern), ExecutiveOrder.summary.ilike(pattern))
        ).order_by(ExecutiveOrder.created_at.desc()).limit(limit)))

    if not allowed_types or "regulatory" in allowed_types:
        searches.append(("regulatory_action", select(RegulatoryAction.id, RegulatoryAction.title, RegulatoryAction.agency, RegulatoryAction.status, RegulatoryAction.created_at).where(
            or_(RegulatoryAction.title.ilike(pattern), RegulatoryAction.summary.ilike(pattern))
        ).order_by(RegulatoryAction.created_at.desc()).limit(limit)))

    if not allowed_types or "judicial" in allowed_types:
        searches.append(("judicial_decision", select(JudicialDecision.id, JudicialDecision.title, JudicialDecision.court, JudicialDecision.case_number, JudicialDecision.created_at).where(
            or_(JudicialDecision.title.ilike(pattern), JudicialDecision.summary.ilike(pattern))
        ).order_by(JudicialDecision.created_at.desc()).limit(limit)))

    if not allowed_types or "press" in allowed_types:
        searches.append(("press_event", select(PressEvent.id, PressEvent.title, PressEvent.source, PressEvent.event_type, PressEvent.created_at).where(
            or_(PressEvent.title.ilike(pattern), PressEvent.summary.ilike(pattern))
        ).order_by(PressEvent.created_at.desc()).limit(limit)))

    if not allowed_types or "interview" in allowed_types:
        searches.append(("interview", select(Interview.id, Interview.title, Interview.source, Interview.created_at).where(
            or_(Interview.title.ilike(pattern), Interview.summary.ilike(pattern))
        ).order_by(Interview.created_at.desc()).limit(limit)))

    if not allowed_types or "guidance" in allowed_types:
        searches.append(("guidance_document", select(GuidanceDocument.id, GuidanceDocument.title, GuidanceDocument.agency, GuidanceDocument.status, GuidanceDocument.created_at).where(
            or_(GuidanceDocument.title.ilike(pattern), GuidanceDocument.summary.ilike(pattern))
        ).order_by(GuidanceDocument.created_at.desc()).limit(limit)))

    if not allowed_types or "directive" in allowed_types:
        searches.append(("military_directive", select(MilitaryDirective.id, MilitaryDirective.title, MilitaryDirective.directive_type, MilitaryDirective.status, MilitaryDirective.created_at).where(
            or_(MilitaryDirective.title.ilike(pattern), MilitaryDirective.summary.ilike(pattern))
        ).order_by(MilitaryDirective.created_at.desc()).limit(limit)))

    if not allowed_types or "contract" in allowed_types:
        searches.append(("contract_award", select(ContractAward.id, ContractAward.title, ContractAward.vendor, ContractAward.created_at).where(
            or_(ContractAward.title.ilike(pattern), ContractAward.summary.ilike(pattern))
        ).order_by(ContractAward.created_at.desc()).limit(limit)))

    if not allowed_types or "testimony" in allowed_types:
        searches.append(("congressional_testimony", select(CongressionalTestimony.id, CongressionalTestimony.title, CongressionalTestimony.committee, CongressionalTestimony.created_at).where(
            or_(CongressionalTestimony.title.ilike(pattern), CongressionalTestimony.summary.ilike(pattern))
        ).order_by(CongressionalTestimony.created_at.desc()).limit(limit)))

    for entity_type, query in searches:
        result = await db.execute(query)
        for row in result.all():
            results.append({
                "type": entity_type,
                "id": row[0],
                "title": row[1],
                "detail": str(row[2]) if len(row) > 2 and row[2] else None,
                "extra": str(row[3]) if len(row) > 3 and row[3] else None,
                "created_at": row[-1].isoformat() if row[-1] else None,
            })

    results.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return results[:limit]
