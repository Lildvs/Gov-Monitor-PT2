"""Regulations.gov API worker -- documents, dockets, and public comments (1,000 req/hr)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.models.jurisdiction import Jurisdiction
from app.models.press_event import PressEvent
from app.models.regulatory_action import RegulatoryAction
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

BASE_URL = "https://api.regulations.gov/v4"
DOCUMENTS_URL = f"{BASE_URL}/documents"
DOCKETS_URL = f"{BASE_URL}/dockets"
COMMENTS_URL = f"{BASE_URL}/comments"


def _strip_tz(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=None)


def _parse_date(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return _strip_tz(dt)
    except (ValueError, AttributeError):
        return None


class RegulationsGovWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "regulations_gov"

    async def get_schedule(self) -> str:
        return "interval_minutes=15"

    async def poll(self) -> list[dict]:
        api_key = settings.regulations_gov_api_key
        if not api_key:
            logger.warning("No Regulations.gov API key configured; skipping poll")
            return []

        headers = {"X-Api-Key": api_key}

        async with async_session() as session:
            row = await session.execute(
                select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US")
            )
            federal_id = row.scalar_one_or_none()
            if federal_id is None:
                logger.error('Jurisdiction "US" not found')
                return []

        results: list[dict] = []

        async with httpx.AsyncClient(timeout=60.0) as client:
            doc_results = await self._poll_documents(client, headers, federal_id)
            results.extend(doc_results)

            await asyncio.sleep(1.0)

            docket_results = await self._poll_dockets(client, headers, federal_id)
            results.extend(docket_results)

            await asyncio.sleep(1.0)

            comment_results = await self._poll_comments(client, headers, federal_id)
            results.extend(comment_results)

        return results

    async def _poll_documents(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        federal_id: int,
    ) -> list[dict]:
        """Fetch recent rules, proposed rules, and notices → RegulatoryAction."""
        summaries: list[dict] = []
        try:
            params = {
                "filter[documentType]": "Rule,Proposed Rule,Notice",
                "sort": "-postedDate",
                "page[size]": "25",
            }
            response = await client.get(DOCUMENTS_URL, params=params, headers=headers)
            response.raise_for_status()
            payload = response.json()

            documents = payload.get("data", [])
            if not isinstance(documents, list):
                logger.error("Unexpected documents payload structure")
                return summaries

            async with async_session() as session:
                for doc in documents:
                    if not isinstance(doc, dict):
                        continue

                    attrs = doc.get("attributes", {})
                    doc_id = doc.get("id", "")
                    if not doc_id:
                        continue

                    source_id = f"regulations_gov:doc:{doc_id}"

                    exists = await session.execute(
                        select(RegulatoryAction.id)
                        .where(RegulatoryAction.source_id == source_id)
                        .limit(1)
                    )
                    if exists.scalar_one_or_none() is not None:
                        summaries.append({"source_id": source_id, "status": "exists"})
                        continue

                    doc_type = attrs.get("documentType", "")
                    status = "proposed" if "Proposed" in doc_type else "final"
                    if doc_type == "Notice":
                        status = "notice"

                    object_id = attrs.get("objectId", doc_id)
                    source_url = f"https://www.regulations.gov/document/{object_id}"

                    ra = RegulatoryAction(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        docket_id=attrs.get("docketId"),
                        agency=attrs.get("agencyId"),
                        action_type=doc_type,
                        title=str(attrs.get("title", "(no title)")),
                        summary=attrs.get("summary") or attrs.get("objectId"),
                        comment_start_date=_parse_date(attrs.get("commentStartDate")),
                        comment_end_date=_parse_date(attrs.get("commentEndDate")),
                        source_url=source_url,
                        status=status,
                    )
                    session.add(ra)
                    summaries.append({"source_id": source_id, "status": "inserted"})

                if any(s["status"] == "inserted" for s in summaries):
                    await session.commit()

        except httpx.HTTPStatusError as exc:
            logger.error("Documents endpoint HTTP %s: %s", exc.response.status_code, exc)
        except httpx.HTTPError as exc:
            logger.error("Documents endpoint request failed: %s", exc)
        except Exception:
            logger.exception("Unexpected error polling documents")

        return summaries

    async def _poll_dockets(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        federal_id: int,
    ) -> list[dict]:
        """Fetch recently-modified dockets → RegulatoryAction (enrich or create)."""
        summaries: list[dict] = []
        try:
            params = {
                "sort": "-lastModifiedDate",
                "page[size]": "25",
            }
            response = await client.get(DOCKETS_URL, params=params, headers=headers)
            response.raise_for_status()
            payload = response.json()

            dockets = payload.get("data", [])
            if not isinstance(dockets, list):
                logger.error("Unexpected dockets payload structure")
                return summaries

            async with async_session() as session:
                dirty = False
                for docket in dockets:
                    if not isinstance(docket, dict):
                        continue

                    attrs = docket.get("attributes", {})
                    docket_id = docket.get("id", "")
                    if not docket_id:
                        continue

                    source_id = f"regulations_gov:docket:{docket_id}"

                    row = await session.execute(
                        select(RegulatoryAction)
                        .where(RegulatoryAction.source_id == source_id)
                        .limit(1)
                    )
                    existing: RegulatoryAction | None = row.scalar_one_or_none()

                    title = str(attrs.get("title", "(no title)"))
                    abstract = attrs.get("abstract") or attrs.get("summary")
                    agency = attrs.get("agencyId")
                    docket_type = attrs.get("docketType", "")
                    source_url = f"https://www.regulations.gov/docket/{docket_id}"

                    status = "open"
                    if docket_type == "Rulemaking":
                        status = "rulemaking"
                    elif docket_type == "Nonrulemaking":
                        status = "nonrulemaking"

                    effective_date = _parse_date(attrs.get("effectiveDate"))
                    modify_date = _parse_date(attrs.get("lastModifiedDate"))

                    if existing is not None:
                        if abstract and not existing.summary:
                            existing.summary = abstract
                        if agency and not existing.agency:
                            existing.agency = agency
                        if modify_date and existing.comment_end_date != modify_date:
                            existing.comment_end_date = modify_date
                        if not existing.source_url:
                            existing.source_url = source_url
                        dirty = True
                        summaries.append({"source_id": source_id, "status": "enriched"})
                    else:
                        ra = RegulatoryAction(
                            jurisdiction_id=federal_id,
                            source_id=source_id,
                            docket_id=docket_id,
                            agency=agency,
                            action_type=docket_type or "Docket",
                            title=title,
                            summary=abstract,
                            comment_start_date=effective_date,
                            comment_end_date=modify_date,
                            source_url=source_url,
                            status=status,
                        )
                        session.add(ra)
                        dirty = True
                        summaries.append({"source_id": source_id, "status": "inserted"})

                if dirty:
                    await session.commit()

        except httpx.HTTPStatusError as exc:
            logger.error("Dockets endpoint HTTP %s: %s", exc.response.status_code, exc)
        except httpx.HTTPError as exc:
            logger.error("Dockets endpoint request failed: %s", exc)
        except Exception:
            logger.exception("Unexpected error polling dockets")

        return summaries

    async def _poll_comments(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        federal_id: int,
    ) -> list[dict]:
        """Fetch recent public comments → PressEvent."""
        summaries: list[dict] = []
        try:
            params = {
                "sort": "-postedDate",
                "page[size]": "25",
            }
            response = await client.get(COMMENTS_URL, params=params, headers=headers)
            response.raise_for_status()
            payload = response.json()

            comments = payload.get("data", [])
            if not isinstance(comments, list):
                logger.error("Unexpected comments payload structure")
                return summaries

            async with async_session() as session:
                for comment in comments:
                    if not isinstance(comment, dict):
                        continue

                    attrs = comment.get("attributes", {})
                    comment_id = comment.get("id", "")
                    if not comment_id:
                        continue

                    source_id = f"regulations_gov:comment:{comment_id}"

                    exists = await session.execute(
                        select(PressEvent.id)
                        .where(PressEvent.source_id == source_id)
                        .limit(1)
                    )
                    if exists.scalar_one_or_none() is not None:
                        summaries.append({"source_id": source_id, "status": "exists"})
                        continue

                    title = str(attrs.get("title", "(no title)"))
                    body = attrs.get("comment") or attrs.get("summary")
                    posted = _parse_date(attrs.get("postedDate"))
                    object_id = attrs.get("objectId", comment_id)
                    url = f"https://www.regulations.gov/comment/{object_id}"

                    pe = PressEvent(
                        jurisdiction_id=federal_id,
                        source="regulations.gov",
                        event_type="public_comment",
                        title=title,
                        summary=body,
                        published_at=posted,
                        url=url,
                        source_id=source_id,
                    )
                    session.add(pe)
                    summaries.append({"source_id": source_id, "status": "inserted"})

                if any(s["status"] == "inserted" for s in summaries):
                    await session.commit()

        except httpx.HTTPStatusError as exc:
            logger.error("Comments endpoint HTTP %s: %s", exc.response.status_code, exc)
        except httpx.HTTPError as exc:
            logger.error("Comments endpoint request failed: %s", exc)
        except Exception:
            logger.exception("Unexpected error polling comments")

        return summaries
