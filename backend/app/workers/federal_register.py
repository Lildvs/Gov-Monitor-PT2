from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
from sqlalchemy import select

from app.database import async_session
from app.dateutils import parse_iso_event_date
from app.models.executive_order import ExecutiveOrder
from app.models.jurisdiction import Jurisdiction
from app.models.regulatory_action import RegulatoryAction
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

FEDERAL_REGISTER_DOCUMENTS_URL = (
    "https://www.federalregister.gov/api/v1/documents.json"
)

# Federal Register API supports server-side field selection via fields[].
# Requesting only what we use shrinks responses by ~60% and keeps polite
# bandwidth use under our 10-min poll cadence.
FR_FIELDS: tuple[str, ...] = (
    "document_number",
    "type",
    "subtype",
    "title",
    "abstract",
    "html_url",
    "pdf_url",
    "agencies",
    "docket_ids",
    "signing_date",
    "publication_date",
    "effective_on",
    "comments_close_on",
)


def _primary_type(doc: dict[str, Any]) -> str:
    types = doc.get("type")
    if isinstance(types, list) and types:
        return str(types[0])
    if isinstance(types, str):
        return types
    return ""


def _primary_subtype(doc: dict[str, Any]) -> str:
    st = doc.get("subtype")
    if isinstance(st, list):
        return " ".join(str(x) for x in st)
    if isinstance(st, str):
        return st
    return ""


class FederalRegisterWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "federal_register"

    async def get_schedule(self) -> str:
        return "10min"

    async def poll(self) -> list[dict]:
        params: list[tuple[str, str]] = [
            ("per_page", "20"),
            ("order", "newest"),
            ("conditions[type][]", "PRESDOCU"),
            ("conditions[type][]", "RULE"),
            ("conditions[type][]", "PRORULE"),
        ]
        params.extend(("fields[]", field) for field in FR_FIELDS)

        async with httpx.AsyncClient(timeout=90.0) as client:
            await asyncio.sleep(1.0)
            response = await client.get(FEDERAL_REGISTER_DOCUMENTS_URL, params=params)
            response.raise_for_status()
            payload: dict[str, Any] = response.json()

        raw_results = payload.get("results")
        if not isinstance(raw_results, list):
            logger.error(
                "Unexpected Federal Register payload: results is %s",
                type(raw_results).__name__,
            )
            return []

        summaries: list[dict] = []

        async with async_session() as session:
            r = await session.execute(
                select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US"),
            )
            federal_id = r.scalar_one_or_none()
            if federal_id is None:
                logger.error('Jurisdiction with abbreviation "US" not found')
                return []

            for doc in raw_results:
                if not isinstance(doc, dict):
                    continue
                doc_num = doc.get("document_number")
                if not doc_num:
                    continue
                source_id = f"federal_register:{doc_num}"

                type_str = _primary_type(doc)
                subtype_str = _primary_subtype(doc)

                is_eo = type_str == "Presidential Document" and (
                    "Executive Order" in subtype_str
                )
                is_rule = type_str in ("Rule", "Proposed Rule")

                if is_eo:
                    exists = await session.execute(
                        select(ExecutiveOrder.id).where(
                            ExecutiveOrder.source_id == source_id,
                        ).limit(1),
                    )
                    if exists.scalar_one_or_none() is not None:
                        summaries.append(
                            {"source_id": source_id, "kind": "executive_order", "status": "exists"},
                        )
                        continue
                    title = doc.get("title") or "(no title)"
                    # Prefer the day the President actually signed; fall back to
                    # FR publication date so the timeline still shows an action date.
                    raw_signing = doc.get("signing_date")
                    raw_pub = doc.get("publication_date")
                    signing_dt = parse_iso_event_date(raw_signing) or parse_iso_event_date(raw_pub)
                    publication_dt = parse_iso_event_date(raw_pub)
                    eo = ExecutiveOrder(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        order_number=str(doc_num),
                        title=str(title),
                        summary=doc.get("abstract"),
                        federal_register_number=str(doc_num),
                        status="signed",
                        full_text_url=doc.get("html_url") or doc.get("pdf_url"),
                        signing_date=signing_dt,
                        publication_date=publication_dt,
                    )
                    session.add(eo)
                    summaries.append(
                        {"source_id": source_id, "kind": "executive_order", "status": "inserted"},
                    )
                elif is_rule:
                    exists = await session.execute(
                        select(RegulatoryAction.id).where(
                            RegulatoryAction.source_id == source_id,
                        ).limit(1),
                    )
                    if exists.scalar_one_or_none() is not None:
                        summaries.append(
                            {"source_id": source_id, "kind": "regulatory_action", "status": "exists"},
                        )
                        continue
                    title = doc.get("title") or "(no title)"
                    agency = None
                    agencies = doc.get("agencies")
                    if isinstance(agencies, list) and agencies:
                        a0 = agencies[0]
                        if isinstance(a0, dict):
                            agency = a0.get("name") or a0.get("raw_name")

                    is_proposed = type_str == "Proposed Rule"
                    publication_dt = parse_iso_event_date(doc.get("publication_date"))
                    effective_dt = parse_iso_event_date(doc.get("effective_on"))
                    # FR comment window: starts at publication, closes at comments_close_on.
                    # Final rules have no open comment window — leave end null.
                    comment_start = publication_dt
                    comment_end = (
                        parse_iso_event_date(doc.get("comments_close_on"))
                        if is_proposed
                        else None
                    )

                    docket_ids = doc.get("docket_ids")
                    docket_id = (
                        str(docket_ids[0])
                        if isinstance(docket_ids, list) and docket_ids
                        else None
                    )

                    ra = RegulatoryAction(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        agency=agency,
                        docket_id=docket_id,
                        action_type=type_str,
                        title=str(title),
                        summary=doc.get("abstract"),
                        source_url=doc.get("html_url"),
                        status="proposed" if is_proposed else "final",
                        comment_start_date=comment_start,
                        comment_end_date=comment_end,
                        effective_date=effective_dt,
                    )
                    session.add(ra)
                    summaries.append(
                        {"source_id": source_id, "kind": "regulatory_action", "status": "inserted"},
                    )
                else:
                    continue

            await session.commit()

        return summaries
