from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.executive_order import ExecutiveOrder
from app.models.jurisdiction import Jurisdiction
from app.models.regulatory_action import RegulatoryAction
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

FEDERAL_REGISTER_DOCUMENTS_URL = (
    "https://www.federalregister.gov/api/v1/documents.json"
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
        params = [
            ("per_page", "20"),
            ("order", "newest"),
            ("conditions[type][]", "PRESDOCU"),
            ("conditions[type][]", "RULE"),
            ("conditions[type][]", "PRORULE"),
        ]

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
                    eo = ExecutiveOrder(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        order_number=str(doc_num),
                        title=str(title),
                        summary=doc.get("abstract"),
                        federal_register_number=str(doc_num),
                        status="signed",
                        full_text_url=doc.get("html_url") or doc.get("pdf_url"),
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
                    ra = RegulatoryAction(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        agency=agency,
                        docket_id=doc.get("docket_ids", [None])[0] if isinstance(doc.get("docket_ids"), list) and doc.get("docket_ids") else None,
                        action_type=type_str,
                        title=str(title),
                        summary=doc.get("abstract"),
                        source_url=doc.get("html_url"),
                        status="proposed" if type_str == "Proposed Rule" else "final",
                    )
                    session.add(ra)
                    summaries.append(
                        {"source_id": source_id, "kind": "regulatory_action", "status": "inserted"},
                    )
                else:
                    continue

            await session.commit()

        return summaries
