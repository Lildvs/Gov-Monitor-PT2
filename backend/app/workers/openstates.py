"""OpenStates API v3 worker -- state-level bill data (500 daily / 1 req/sec)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.models.bill import Bill
from app.models.jurisdiction import Jurisdiction
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

OPENSTATES_BILLS_URL = "https://v3.openstates.org/bills"

ALL_STATE_ABBRS = [
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga",
    "hi", "id", "il", "in", "ia", "ks", "ky", "la", "me", "md",
    "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj",
    "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc",
    "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy",
    "dc",
]

BILLS_PER_STATE = 20
STATES_PER_POLL = 5
RATE_LIMIT_DELAY = 1.2

_rotation_index = 0


def _parse_date(val: str | None) -> datetime | None:
    if not val:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(val, fmt)
            return dt.replace(tzinfo=None)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None)
    except (ValueError, AttributeError):
        return None


class OpenStatesWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "openstates"

    async def get_schedule(self) -> str:
        return "daily"

    async def poll(self) -> list[dict]:
        if not settings.openstates_api_key.strip():
            logger.warning("OpenStates API key is empty; skipping poll")
            return []

        jurisdiction_map = await self._build_jurisdiction_map()
        if not jurisdiction_map:
            logger.warning("No jurisdictions found; skipping OpenStates poll")
            return []

        states = self._next_rotation_states()
        logger.info("OpenStates polling bills for states: %s", states)

        results: list[dict] = []
        headers = {"X-API-KEY": settings.openstates_api_key}

        since = (datetime.utcnow() - timedelta(days=30)).strftime("%Y-%m-%d")

        async with httpx.AsyncClient(timeout=60.0) as client:
            for state_abbr in states:
                try:
                    await asyncio.sleep(RATE_LIMIT_DELAY)

                    params: dict[str, Any] = {
                        "jurisdiction": state_abbr,
                        "sort": "updated_desc",
                        "per_page": BILLS_PER_STATE,
                        "page": 1,
                        "updated_since": since,
                    }

                    response = await client.get(
                        OPENSTATES_BILLS_URL,
                        headers=headers,
                        params=params,
                    )

                    if response.status_code == 429:
                        logger.warning(
                            "OpenStates rate limited; stopping early at state=%s",
                            state_abbr,
                        )
                        break

                    response.raise_for_status()
                    payload = response.json()

                    bills_raw = payload.get("results", [])
                    if not isinstance(bills_raw, list):
                        logger.warning(
                            "Unexpected OpenStates response for %s", state_abbr,
                        )
                        continue

                    jid = jurisdiction_map.get(state_abbr.upper())
                    if not jid:
                        logger.warning(
                            "No jurisdiction for state %s", state_abbr,
                        )
                        continue

                    persisted = await self._persist_bills(bills_raw, jid, state_abbr)
                    results.extend(persisted)

                except httpx.HTTPStatusError as exc:
                    logger.error(
                        "OpenStates HTTP error for %s: %s",
                        state_abbr,
                        exc.response.status_code,
                    )
                except Exception:
                    logger.exception(
                        "OpenStates error polling state=%s", state_abbr,
                    )

        logger.info(
            "OpenStates poll complete — %d bills from %d states",
            len(results),
            len(states),
        )
        return results

    async def _persist_bills(
        self,
        bills_raw: list[dict[str, Any]],
        jurisdiction_id: int,
        state_abbr: str,
    ) -> list[dict]:
        """Persist bills into the database, deduplicating by source_id."""
        results: list[dict] = []

        async with async_session() as db:
            for raw in bills_raw:
                if not isinstance(raw, dict):
                    continue

                openstates_id = raw.get("id", "")
                if not openstates_id:
                    continue

                source_id = f"openstates:{openstates_id}"

                existing = await db.execute(
                    select(Bill.id)
                    .where(Bill.source_id == source_id)
                    .limit(1),
                )
                if existing.scalar_one_or_none() is not None:
                    results.append({"source_id": source_id, "status": "exists"})
                    continue

                identifier = raw.get("identifier", "")
                title = raw.get("title", "(no title)")
                session_val = raw.get("legislative_session", {})
                session_name = (
                    session_val.get("identifier", "")
                    if isinstance(session_val, dict)
                    else str(session_val)
                )

                abstracts = raw.get("abstracts", [])
                summary = None
                if abstracts and isinstance(abstracts, list):
                    first_abstract = abstracts[0]
                    if isinstance(first_abstract, dict):
                        summary = first_abstract.get("abstract", "")
                    elif isinstance(first_abstract, str):
                        summary = first_abstract

                classification = raw.get("classification", [])
                chamber = None
                if raw.get("from_organization"):
                    org = raw["from_organization"]
                    if isinstance(org, dict):
                        chamber = org.get("classification")

                updated = _parse_date(raw.get("updated_at"))
                created = _parse_date(raw.get("created_at"))

                subjects_list = raw.get("subject", [])
                subjects_str = None
                if subjects_list and isinstance(subjects_list, list):
                    subjects_str = "; ".join(str(s) for s in subjects_list)

                sources = raw.get("sources", [])
                full_text_url = None
                if sources and isinstance(sources, list):
                    for src in sources:
                        if isinstance(src, dict) and src.get("url"):
                            full_text_url = src["url"]
                            break

                status = "introduced"
                if isinstance(classification, list):
                    if "passed" in classification:
                        status = "passed"
                    elif "resolution" in classification:
                        status = "resolution"

                bill = Bill(
                    jurisdiction_id=jurisdiction_id,
                    source_id=source_id,
                    bill_number=identifier,
                    title=str(title)[:2000],
                    summary=summary[:2000] if summary else None,
                    status=status,
                    introduced_date=created,
                    last_action_date=updated,
                    chamber=chamber,
                    session=session_name,
                    subjects=subjects_str,
                    full_text_url=full_text_url,
                )
                db.add(bill)
                results.append({"source_id": source_id, "status": "inserted"})

            if results:
                await db.commit()

        return results

    @staticmethod
    async def _build_jurisdiction_map() -> dict[str, int]:
        async with async_session() as session:
            rows = (
                await session.execute(
                    select(Jurisdiction.abbreviation, Jurisdiction.id),
                )
            ).all()
        return {abbr.upper(): jid for abbr, jid in rows}

    @staticmethod
    def _next_rotation_states() -> list[str]:
        """Return the next STATES_PER_POLL states in round-robin order."""
        global _rotation_index
        start = _rotation_index % len(ALL_STATE_ABBRS)
        end = start + STATES_PER_POLL
        states = ALL_STATE_ABBRS[start:end]
        if end > len(ALL_STATE_ABBRS):
            states += ALL_STATE_ABBRS[: end - len(ALL_STATE_ABBRS)]
        _rotation_index = end % len(ALL_STATE_ABBRS)
        return states
