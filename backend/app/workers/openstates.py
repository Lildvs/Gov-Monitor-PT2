"""OpenStates API v3 worker -- state-level bill data (500 daily / 1 req/sec)."""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.dateutils import parse_iso_event_date
from app.models.bill import Bill, BillAction
from app.models.jurisdiction import Jurisdiction
from app.services.bill_status import (
    _load_normalization_index,
    classify_action,
    derive_bill_status,
    set_bill_status,
)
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


def _extract_action_dates(
    actions: list[dict[str, Any]] | Any,
) -> tuple[datetime | None, datetime | None]:
    """Return ``(introduced_date, last_action_date)`` from an OpenStates actions list.

    The first action classified as ``introduction`` gives the real introduction
    date. The most recent action (max by ``order`` if present, else last in
    the array) gives the last-action date. Both ``None`` if list is missing or
    every entry fails to parse.
    """
    if not isinstance(actions, list) or not actions:
        return None, None

    introduced: datetime | None = None
    for entry in actions:
        if not isinstance(entry, dict):
            continue
        cls = entry.get("classification")
        if isinstance(cls, list) and "introduction" in cls:
            introduced = parse_iso_event_date(entry.get("date"))
            if introduced is not None:
                break

    sortable: list[tuple[int, datetime]] = []
    for idx, entry in enumerate(actions):
        if not isinstance(entry, dict):
            continue
        order_val = entry.get("order")
        sort_key = order_val if isinstance(order_val, int) else idx
        parsed = parse_iso_event_date(entry.get("date"))
        if parsed is not None:
            sortable.append((sort_key, parsed))

    last_action = max(sortable, key=lambda x: x[0])[1] if sortable else None
    return introduced, last_action


class OpenStatesWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "openstates"

    async def get_schedule(self) -> str:
        return "daily"

    @property
    def rotation_cycles(self) -> int:
        return math.ceil(len(ALL_STATE_ABBRS) / STATES_PER_POLL)

    async def poll(self) -> list[dict]:
        states = self._next_rotation_states()
        return await self._poll_states(states)

    async def _poll_states(self, states: list[str]) -> list[dict]:
        if not settings.openstates_api_key.strip():
            logger.warning("OpenStates API key is empty; skipping poll")
            return []

        jurisdiction_map = await self._build_jurisdiction_map()
        if not jurisdiction_map:
            logger.warning("No jurisdictions found; skipping OpenStates poll")
            return []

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
                        "include": "actions",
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

                introduced_from_actions, last_action_from_actions = _extract_action_dates(
                    raw.get("actions"),
                )
                introduced = introduced_from_actions or parse_iso_event_date(
                    raw.get("first_action_date") or raw.get("created_at"),
                )
                last_action = last_action_from_actions or parse_iso_event_date(
                    raw.get("latest_action_date") or raw.get("updated_at"),
                )

                subjects_list = raw.get("subject", [])
                subjects_str = None
                if subjects_list and isinstance(subjects_list, list):
                    subjects_str = "; ".join(str(s) for s in subjects_list)

                full_text_url: str | None = None
                sources = raw.get("sources", [])
                if sources and isinstance(sources, list):
                    for src in sources:
                        if isinstance(src, dict) and src.get("url"):
                            full_text_url = src["url"]
                            break
                if not full_text_url and identifier:
                    safe_num = identifier.replace(" ", "+")
                    full_text_url = (
                        f"https://legiscan.com/{state_abbr}"
                        f"/search?keyword={safe_num}"
                    )

                # OpenStates ``classification`` is the bill TYPE (bill,
                # resolution, joint resolution, etc.) NOT a lifecycle status.
                # A resolution can still be ``introduced`` / ``passed`` /
                # ``failed``; treating "resolution" as a status was a long-
                # standing bug that misrouted 13 rows in production.
                # Real status comes from the actions walker below; the seed
                # value here is just a starting point for new rows.
                status = "introduced"
                if isinstance(classification, list) and "passed" in classification:
                    status = "passed"

                norm_index = await _load_normalization_index(db)

                bill = Bill(
                    jurisdiction_id=jurisdiction_id,
                    source_id=source_id,
                    bill_number=identifier,
                    title=str(title)[:2000],
                    summary=summary[:2000] if summary else None,
                    status=status,
                    introduced_date=introduced,
                    last_action_date=last_action,
                    chamber=chamber,
                    session=session_name,
                    subjects=subjects_str,
                    full_text_url=full_text_url,
                )
                db.add(bill)
                await db.flush()

                actions_raw = raw.get("actions") or []
                ingested_actions: list[BillAction] = []
                if isinstance(actions_raw, list):
                    for entry in actions_raw:
                        if not isinstance(entry, dict):
                            continue
                        a_date = parse_iso_event_date(entry.get("date"))
                        a_desc = entry.get("description") or ""
                        # OpenStates exposes the canonical lifecycle slug on
                        # each action via ``classification`` (e.g.
                        # ``["referral-committee"]``). Prefer that over the
                        # human-readable description because the slugs are
                        # already normalized upstream.
                        cls_list = entry.get("classification") or []
                        slug = (
                            cls_list[0]
                            if isinstance(cls_list, list) and cls_list
                            else None
                        )
                        a_type = await classify_action(
                            slug or a_desc,
                            source="openstates",
                            session=db,
                            index=norm_index,
                        )
                        action_chamber = None
                        org = entry.get("organization")
                        if isinstance(org, dict):
                            action_chamber = org.get("classification")
                        ba = BillAction(
                            bill_id=bill.id,
                            action_date=a_date,
                            action_type=a_type,
                            description=a_desc[:2000] if a_desc else None,
                            chamber=action_chamber,
                        )
                        db.add(ba)
                        ingested_actions.append(ba)

                if ingested_actions:
                    derived = await derive_bill_status(
                        bill,
                        ingested_actions,
                        session=db,
                        source="openstates",
                        index=norm_index,
                    )
                    set_bill_status(bill, derived or status, when=last_action)
                else:
                    set_bill_status(bill, status, when=last_action)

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
