from __future__ import annotations

import logging
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.judicial_decision import JudicialDecision
from app.schemas.judicial_decision import (
    CourtListenerSourceDetail,
    JudicialDecisionResponse,
    OpinionDetail,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/judicial", tags=["judicial"])

CL_API = "https://www.courtlistener.com/api/rest/v4/"
_DOCKET_WEB_RE = re.compile(r"courtlistener\.com/docket/(\d+)")
_CLUSTER_RE = re.compile(r"courtlistener\.com/opinion/(\d+)")
_CL_API_DOCKET_RE = re.compile(r"api/rest/v4/dockets/(\d+)")


@router.get("/", response_model=list[JudicialDecisionResponse])
async def list_judicial_decisions(
    jurisdiction_id: int | None = Query(None),
    court: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[JudicialDecisionResponse]:
    query = select(JudicialDecision)
    if jurisdiction_id is not None:
        query = query.where(JudicialDecision.jurisdiction_id == jurisdiction_id)
    if court is not None:
        query = query.where(JudicialDecision.court == court)
    query = query.order_by(
        JudicialDecision.decision_date.desc().nulls_last(),
        JudicialDecision.id.desc(),
    ).limit(limit).offset(offset)
    result = await db.execute(query)
    return [JudicialDecisionResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/count")
async def count_judicial_decisions(
    jurisdiction_id: int | None = Query(None),
    court: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    query = select(func.count(JudicialDecision.id))
    if jurisdiction_id is not None:
        query = query.where(JudicialDecision.jurisdiction_id == jurisdiction_id)
    if court is not None:
        query = query.where(JudicialDecision.court == court)
    result = await db.execute(query)
    return {"total": result.scalar_one()}


@router.get("/{decision_id}", response_model=JudicialDecisionResponse)
async def get_judicial_decision(
    decision_id: int,
    db: AsyncSession = Depends(get_db),
) -> JudicialDecisionResponse:
    result = await db.execute(
        select(JudicialDecision).where(JudicialDecision.id == decision_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return JudicialDecisionResponse.model_validate(item)


@router.get("/{decision_id}/source", response_model=CourtListenerSourceDetail)
async def get_source_detail(
    decision_id: int,
    db: AsyncSession = Depends(get_db),
) -> CourtListenerSourceDetail:
    """Fetch enriched detail from CourtListener using our API token."""
    result = await db.execute(
        select(JudicialDecision).where(JudicialDecision.id == decision_id),
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")

    token = settings.courtlistener_token
    if not token:
        raise HTTPException(status_code=503, detail="CourtListener token not configured")

    source_id = item.source_id
    opinion_url = item.opinion_url or ""

    headers = {"Authorization": f"Token {token}"}

    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        docket_id = _extract_docket_id(source_id, opinion_url)
        cluster_id = _extract_cluster_id(source_id, opinion_url)

        detail = CourtListenerSourceDetail()

        if cluster_id:
            detail = await _fetch_cluster_detail(client, cluster_id, detail)

        if docket_id:
            detail = await _fetch_docket_detail(client, docket_id, detail, db, item)
            if not cluster_id and detail.opinion_page_url:
                discovered_cid = _extract_cluster_id("", detail.opinion_page_url)
                if discovered_cid:
                    detail = await _fetch_cluster_detail(client, discovered_cid, detail)

        if not cluster_id and not docket_id:
            opinion_id = _extract_opinion_id(source_id)
            if opinion_id:
                op = await _fetch_single_opinion(client, opinion_id)
                if op:
                    detail.opinions = [op]
                    detail.case_name = detail.case_name or f"Opinion {opinion_id}"

    return detail


@router.post("/repair-urls")
async def repair_docket_urls(
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Batch repair: resolve old /docket/ web URLs to opinion or API URLs.

    Processes `limit` records per call to stay within rate limits.
    Call repeatedly until repaired == 0.
    """
    import asyncio

    token = settings.courtlistener_token
    if not token:
        raise HTTPException(status_code=503, detail="CourtListener token not configured")

    result = await db.execute(
        select(JudicialDecision)
        .where(JudicialDecision.opinion_url.like("%courtlistener.com/docket/%"))
        .limit(limit)
    )
    broken = result.scalars().all()
    if not broken:
        return {"repaired": 0, "remaining": 0}

    headers = {"Authorization": f"Token {token}"}
    repaired = 0

    async with httpx.AsyncClient(timeout=15.0, headers=headers) as client:
        for item in broken:
            match = _DOCKET_WEB_RE.search(item.opinion_url or "")
            if not match:
                continue
            docket_id = match.group(1)
            try:
                resp = await client.get(
                    f"{CL_API}dockets/{docket_id}/",
                    params={"fields": "clusters,absolute_url"},
                )
                resp.raise_for_status()
                data = resp.json()

                clusters = data.get("clusters", [])
                new_url: str | None = None
                if clusters:
                    cid = _id_from_cluster_url(str(clusters[0]))
                    if cid:
                        new_url = f"https://www.courtlistener.com/opinion/{cid}/"

                if not new_url:
                    new_url = f"{CL_API}dockets/{docket_id}/"

                await db.execute(
                    update(JudicialDecision)
                    .where(JudicialDecision.id == item.id)
                    .values(opinion_url=new_url[:500]),
                )
                repaired += 1
            except Exception:
                logger.warning("Failed to repair URL for decision %d", item.id)

            await asyncio.sleep(0.5)

    await db.commit()

    remaining_result = await db.execute(
        select(JudicialDecision.id)
        .where(JudicialDecision.opinion_url.like("%courtlistener.com/docket/%"))
    )
    remaining = len(remaining_result.scalars().all())

    return {"repaired": repaired, "remaining": remaining}


def _extract_docket_id(source_id: str, url: str) -> str | None:
    if "docket:" in source_id:
        return source_id.split("docket:")[-1]
    match = _DOCKET_WEB_RE.search(url) or _CL_API_DOCKET_RE.search(url)
    return match.group(1) if match else None


def _extract_cluster_id(source_id: str, url: str) -> str | None:
    if source_id.startswith("courtlistener:") and source_id.count(":") == 1:
        return source_id.split(":")[-1]
    match = _CLUSTER_RE.search(url)
    return match.group(1) if match else None


def _extract_opinion_id(source_id: str) -> str | None:
    if "opinion:" in source_id:
        return source_id.split("opinion:")[-1]
    return None


def _id_from_cluster_url(url: str) -> str | None:
    if not url:
        return None
    parts = url.rstrip("/").split("/")
    return parts[-1] if parts else None


async def _fetch_cluster_detail(
    client: httpx.AsyncClient,
    cluster_id: str,
    detail: CourtListenerSourceDetail,
) -> CourtListenerSourceDetail:
    try:
        resp = await client.get(
            f"{CL_API}clusters/{cluster_id}/",
            params={
                "fields": "case_name,case_name_full,case_name_short,"
                "docket,docket_id,date_filed,judges,sub_opinions,"
                "syllabus,headnotes,summary,disposition,"
                "procedural_history,posture,precedential_status,"
                "citation_count,citations,cross_reference,"
                "nature_of_suit,attorneys,arguments,panel",
            },
        )
        resp.raise_for_status()
        data = resp.json()

        detail.case_name = data.get("case_name")
        detail.case_name_full = data.get("case_name_full") or None
        detail.date_filed = data.get("date_filed")
        detail.judges = data.get("judges")
        detail.disposition = data.get("disposition") or None
        detail.procedural_history = data.get("procedural_history") or None
        detail.posture = data.get("posture") or None
        detail.syllabus = data.get("syllabus") or None
        detail.headnotes = data.get("headnotes") or None
        detail.precedential_status = data.get("precedential_status")
        detail.citation_count = data.get("citation_count")
        detail.cross_reference = data.get("cross_reference") or None
        detail.nature_of_suit = detail.nature_of_suit or data.get("nature_of_suit") or None
        detail.attorneys = data.get("attorneys") or None
        detail.opinion_page_url = f"https://www.courtlistener.com/opinion/{cluster_id}/"

        raw_citations = data.get("citations") or []
        if raw_citations:
            detail.citations = [
                c.get("cite", str(c)) if isinstance(c, dict) else str(c)
                for c in raw_citations
            ]

        sub_opinions = data.get("sub_opinions", [])
        opinions_list: list[OpinionDetail] = []
        for op_url in sub_opinions:
            op_id = _id_from_cluster_url(str(op_url))
            if op_id:
                op_detail = await _fetch_single_opinion(client, op_id)
                if op_detail:
                    opinions_list.append(op_detail)
        if opinions_list:
            detail.opinions = opinions_list

        if not any(o.text for o in (detail.opinions or [])):
            detail.syllabus = detail.syllabus or data.get("syllabus") or data.get("headnotes")
    except Exception:
        logger.exception("Failed to fetch cluster %s", cluster_id)
    return detail


async def _fetch_docket_detail(
    client: httpx.AsyncClient,
    docket_id: str,
    detail: CourtListenerSourceDetail,
    db: AsyncSession,
    item: JudicialDecision,
) -> CourtListenerSourceDetail:
    try:
        resp = await client.get(
            f"{CL_API}dockets/{docket_id}/",
            params={
                "fields": "case_name,case_name_full,docket_number,"
                "court_id,date_filed,date_terminated,date_last_filing,"
                "cause,nature_of_suit,jurisdiction_type,jury_demand,"
                "clusters,absolute_url,judges,"
                "assigned_to_str,referred_to_str,"
                "pacer_case_id,panel_str",
            },
        )
        resp.raise_for_status()
        data = resp.json()

        detail.case_name = detail.case_name or data.get("case_name")
        detail.case_name_full = detail.case_name_full or data.get("case_name_full") or None
        detail.docket_number = data.get("docket_number")
        detail.court_id = data.get("court_id")
        detail.court_name = data.get("court_id")
        detail.date_filed = detail.date_filed or data.get("date_filed")
        detail.date_terminated = data.get("date_terminated")
        detail.date_last_filing = data.get("date_last_filing")
        detail.cause = data.get("cause") or None
        detail.nature_of_suit = detail.nature_of_suit or data.get("nature_of_suit") or None
        detail.jurisdiction_type = data.get("jurisdiction_type") or None
        detail.jury_demand = data.get("jury_demand") or None
        detail.judges = detail.judges or data.get("judges") or data.get("panel_str") or None
        detail.assigned_to = data.get("assigned_to_str") or None
        detail.referred_to = data.get("referred_to_str") or None
        detail.pacer_case_id = data.get("pacer_case_id") or None

        clusters = data.get("clusters", [])
        if clusters and not detail.opinion_page_url:
            cid = _id_from_cluster_url(str(clusters[0]))
            if cid:
                detail.opinion_page_url = f"https://www.courtlistener.com/opinion/{cid}/"
                new_url = detail.opinion_page_url
                if item.opinion_url and "courtlistener.com/docket/" in item.opinion_url:
                    await db.execute(
                        update(JudicialDecision)
                        .where(JudicialDecision.id == item.id)
                        .values(opinion_url=new_url[:500]),
                    )
                    await db.commit()
    except Exception:
        logger.exception("Failed to fetch docket %s", docket_id)
    return detail


async def _fetch_single_opinion(
    client: httpx.AsyncClient,
    opinion_id: str,
) -> OpinionDetail | None:
    try:
        resp = await client.get(
            f"{CL_API}opinions/{opinion_id}/",
            params={
                "fields": "id,type,author_str,plain_text,html_with_citations,"
                "download_url,page_count,per_curiam,opinions_cited",
            },
        )
        resp.raise_for_status()
        data = resp.json()

        text = data.get("plain_text") or ""
        if not text:
            html = data.get("html_with_citations") or ""
            text = re.sub(r"<[^>]+>", " ", html)
            text = re.sub(r"\s+", " ", text).strip()

        cited = data.get("opinions_cited") or []

        return OpinionDetail(
            opinion_id=data.get("id"),
            type=data.get("type"),
            author=data.get("author_str") or None,
            text=text[:8000] if text else None,
            download_url=data.get("download_url") or None,
            page_count=data.get("page_count"),
            per_curiam=data.get("per_curiam"),
            opinions_cited_count=len(cited) if cited else None,
        )
    except Exception:
        logger.warning("Failed to fetch opinion %s", opinion_id)
        return None
