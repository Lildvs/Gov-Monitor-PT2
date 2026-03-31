from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.models.bill import Bill
from app.models.congressional_testimony import CongressionalTestimony
from app.models.executive_order import ExecutiveOrder
from app.models.jurisdiction import Jurisdiction
from app.models.official import Official
from app.models.organization import Organization
from app.models.personnel_action import PersonnelAction
from app.models.press_event import PressEvent
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

BASE_URL = "https://api.congress.gov/v3"
PAGE_LIMIT = 20
RATE_LIMIT_SLEEP = 0.5


def _parse_dt(value: str | None) -> datetime | None:
    """Return a timezone-naive datetime, or None on failure."""
    if not value:
        return None
    cleaned = value.replace("Z", "")
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is not None:
            dt = dt.replace(tzinfo=None)
        return dt
    except ValueError:
        return None


def _current_congress() -> int:
    return ((datetime.now().year - 1789) // 2) + 1


class CongressWorker(BaseWorker):
    """Exhaustive Congress.gov API v3 worker.

    Polls eight endpoint groups, persisting results into the appropriate
    database models.  Each group is isolated so a failure in one does not
    prevent the others from completing.
    """

    def get_source_name(self) -> str:
        return "congress_gov"

    async def get_schedule(self) -> str:
        return "5min"

    # ── helpers ────────────────────────────────────────────────────────

    def _base_params(self, **extra: Any) -> dict[str, Any]:
        params: dict[str, Any] = {
            "api_key": settings.congress_api_key,
            "limit": PAGE_LIMIT,
        }
        params.update(extra)
        return params

    async def _api_get(
        self,
        client: httpx.AsyncClient,
        path: str,
        **extra_params: Any,
    ) -> dict[str, Any]:
        resp = await client.get(
            f"{BASE_URL}{path}",
            params=self._base_params(**extra_params),
        )
        resp.raise_for_status()
        await asyncio.sleep(RATE_LIMIT_SLEEP)
        return resp.json()

    async def _federal_id(self, session: Any) -> int | None:
        row = await session.execute(
            select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US"),
        )
        return row.scalar_one_or_none()

    async def _find_or_create_org(
        self,
        session: Any,
        name: str,
        org_type: str = "executive_department",
        branch: str = "executive",
    ) -> Organization:
        row = await session.execute(
            select(Organization).where(Organization.name == name).limit(1),
        )
        org = row.scalar_one_or_none()
        if org is not None:
            return org
        org = Organization(name=name, org_type=org_type, branch=branch)
        session.add(org)
        await session.flush()
        return org

    # ── poll orchestrator ──────────────────────────────────────────────

    async def poll(self) -> list[dict]:
        if not settings.congress_api_key.strip():
            logger.warning("Congress.gov API key is empty; skipping poll")
            return []

        results: list[dict] = []
        async with httpx.AsyncClient(timeout=60.0) as client:
            for fetcher in (
                self._poll_bills,
                self._poll_amendments,
                self._poll_members,
                self._poll_committees,
                self._poll_hearings,
                self._poll_nominations,
                self._poll_treaties,
                self._poll_congressional_record,
            ):
                try:
                    group = await fetcher(client)
                    results.extend(group)
                except Exception:
                    logger.exception(
                        "Congress worker error in %s",
                        fetcher.__name__,
                    )
        return results

    # ── 1. Bills ───────────────────────────────────────────────────────

    async def _poll_bills(self, client: httpx.AsyncClient) -> list[dict]:
        payload = await self._api_get(client, "/bill", sort="updateDate+desc")
        bills_raw = payload.get("bills")
        if not isinstance(bills_raw, list):
            logger.error(
                "Unexpected bills payload type: %s",
                type(bills_raw).__name__,
            )
            return []

        results: list[dict] = []
        async with async_session() as session:
            federal_id = await self._federal_id(session)
            if federal_id is None:
                logger.error('Jurisdiction "US" not found')
                return []

            for raw in bills_raw:
                if not isinstance(raw, dict):
                    continue
                if isinstance(raw.get("bill"), dict):
                    raw = raw["bill"]

                congress = raw.get("congress")
                bill_type = raw.get("type")
                number = raw.get("number")
                if congress is None or not bill_type or number is None:
                    continue

                type_norm = str(bill_type).strip().upper()
                num_str = str(number).strip()
                source_id = f"congress:{congress}-{type_norm}-{num_str}"

                exists = await session.execute(
                    select(Bill.id).where(Bill.source_id == source_id).limit(1),
                )
                if exists.scalar_one_or_none() is not None:
                    results.append(
                        {"source_id": source_id, "status": "already_tracked"},
                    )
                    continue

                title = raw.get("title") or raw.get("titleText") or "(no title)"
                update_raw = raw.get("updateDate") or raw.get("update_date")
                last_action = (
                    _parse_dt(update_raw) if isinstance(update_raw, str) else None
                )
                introduced = _parse_dt(raw.get("introducedDate"))
                origin = raw.get("originChamber") or raw.get("originChamberCode")

                bill = Bill(
                    jurisdiction_id=federal_id,
                    source_id=source_id,
                    bill_number=f"{type_norm} {num_str}",
                    title=str(title),
                    summary=None,
                    status="introduced",
                    introduced_date=introduced,
                    last_action_date=last_action,
                    chamber=str(origin).strip() if origin else None,
                    session=str(congress) if congress is not None else None,
                )
                session.add(bill)
                await session.flush()
                results.append({"source_id": source_id, "status": "inserted"})

            await session.commit()
        return results

    # ── 2. Amendments (enrich existing bills) ──────────────────────────

    async def _poll_amendments(self, client: httpx.AsyncClient) -> list[dict]:
        payload = await self._api_get(
            client, "/amendment", sort="updateDate+desc",
        )
        amendments = payload.get("amendments")
        if not isinstance(amendments, list):
            return []

        results: list[dict] = []
        async with async_session() as session:
            for raw in amendments:
                if not isinstance(raw, dict):
                    continue
                amended_bill = raw.get("amendedBill")
                if not isinstance(amended_bill, dict):
                    continue

                bc = amended_bill.get("congress")
                bt = amended_bill.get("type")
                bn = amended_bill.get("number")
                if bc is None or not bt or bn is None:
                    continue

                bill_sid = (
                    f"congress:{bc}-{str(bt).strip().upper()}-{str(bn).strip()}"
                )
                row = await session.execute(
                    select(Bill).where(Bill.source_id == bill_sid).limit(1),
                )
                bill = row.scalar_one_or_none()
                if bill is None:
                    continue

                latest = raw.get("latestAction")
                if isinstance(latest, dict):
                    action_dt = _parse_dt(latest.get("actionDate"))
                    if action_dt and (
                        bill.last_action_date is None
                        or action_dt > bill.last_action_date
                    ):
                        bill.last_action_date = action_dt

                desc = raw.get("description") or raw.get("purpose") or ""
                if desc:
                    tag = f"[Amendment] {desc}"
                    if bill.summary and tag not in bill.summary:
                        bill.summary = f"{bill.summary}\n{tag}"
                    elif not bill.summary:
                        bill.summary = tag

                results.append(
                    {"source_id": bill_sid, "status": "enriched_amendment"},
                )

            await session.commit()
        return results

    # ── 3. Members → Official ─────────────────────────────────────────

    async def _poll_members(self, client: httpx.AsyncClient) -> list[dict]:
        payload = await self._api_get(client, "/member")
        members = payload.get("members")
        if not isinstance(members, list):
            return []

        results: list[dict] = []
        async with async_session() as session:
            federal_id = await self._federal_id(session)
            if federal_id is None:
                logger.error('Jurisdiction "US" not found')
                return []

            for raw in members:
                if not isinstance(raw, dict):
                    continue
                bioguide = raw.get("bioguideId")
                if not bioguide:
                    continue

                source_id = f"congress:member:{bioguide}"
                exists = await session.execute(
                    select(Official.id)
                    .where(Official.source_id == source_id)
                    .limit(1),
                )
                if exists.scalar_one_or_none() is not None:
                    results.append(
                        {"source_id": source_id, "status": "already_tracked"},
                    )
                    continue

                name = raw.get("name") or ""
                if isinstance(name, str) and ", " in name:
                    last, first = name.split(", ", 1)
                    name = f"{first} {last}"

                party = raw.get("partyName") or raw.get("party")
                state = raw.get("state") or ""
                district_num = raw.get("district")
                district = (
                    f"{state}-{district_num}" if district_num else state or None
                )

                chamber = None
                terms = raw.get("terms")
                if isinstance(terms, dict):
                    items = terms.get("item")
                    if isinstance(items, list) and items:
                        last_term = items[-1]
                        if isinstance(last_term, dict):
                            chamber = last_term.get("chamber")
                elif isinstance(terms, list) and terms:
                    last_term = terms[-1]
                    if isinstance(last_term, dict):
                        chamber = last_term.get("chamber")

                depiction = raw.get("depiction")
                photo_url = (
                    depiction.get("imageUrl")
                    if isinstance(depiction, dict)
                    else None
                )

                title = raw.get("title") or (
                    "Senator"
                    if chamber and "senate" in str(chamber).lower()
                    else "Representative"
                )

                official = Official(
                    jurisdiction_id=federal_id,
                    name=name or "(unknown)",
                    title=title,
                    party=party,
                    chamber=chamber,
                    district=district,
                    photo_url=photo_url,
                    source_id=source_id,
                )
                session.add(official)
                await session.flush()
                results.append({"source_id": source_id, "status": "inserted"})

            await session.commit()
        return results

    # ── 4. Committees → Organization ──────────────────────────────────

    async def _poll_committees(self, client: httpx.AsyncClient) -> list[dict]:
        results: list[dict] = []
        for chamber in ("house", "senate", "joint"):
            try:
                payload = await self._api_get(
                    client, f"/committee/{chamber}",
                )
            except httpx.HTTPStatusError:
                logger.warning(
                    "Failed to fetch %s committees; skipping", chamber,
                )
                continue

            committees = payload.get("committees")
            if not isinstance(committees, list):
                continue

            async with async_session() as session:
                for raw in committees:
                    if not isinstance(raw, dict):
                        continue
                    name = raw.get("name")
                    if not name:
                        continue
                    system_code = raw.get("systemCode") or ""

                    if system_code:
                        dup = await session.execute(
                            select(Organization.id).where(
                                Organization.abbreviation == system_code,
                                Organization.org_type == "committee",
                            ).limit(1),
                        )
                        if dup.scalar_one_or_none() is not None:
                            results.append(
                                {
                                    "abbreviation": system_code,
                                    "status": "already_tracked",
                                },
                            )
                            continue

                    dup_name = await session.execute(
                        select(Organization.id).where(
                            Organization.name == name,
                            Organization.org_type == "committee",
                        ).limit(1),
                    )
                    if dup_name.scalar_one_or_none() is not None:
                        results.append(
                            {"name": name, "status": "already_tracked"},
                        )
                        continue

                    org = Organization(
                        name=name,
                        abbreviation=system_code or None,
                        org_type="committee",
                        branch="legislative",
                        website_url=raw.get("url") or None,
                    )
                    session.add(org)
                    await session.flush()
                    results.append(
                        {
                            "abbreviation": system_code or name,
                            "status": "inserted",
                        },
                    )

                await session.commit()

        return results

    # ── 5. Hearings → CongressionalTestimony ──────────────────────────

    async def _poll_hearings(self, client: httpx.AsyncClient) -> list[dict]:
        congress = _current_congress()
        payload = await self._api_get(client, f"/hearing/{congress}")
        hearings = payload.get("hearings")
        if not isinstance(hearings, list):
            return []

        results: list[dict] = []
        async with async_session() as session:
            for raw in hearings:
                if not isinstance(raw, dict):
                    continue

                chamber = raw.get("chamber") or ""
                number = raw.get("number") or raw.get("hearingId") or ""
                source_id = f"congress:hearing:{congress}-{chamber}-{number}"

                exists = await session.execute(
                    select(CongressionalTestimony.id)
                    .where(CongressionalTestimony.source_id == source_id)
                    .limit(1),
                )
                if exists.scalar_one_or_none() is not None:
                    results.append(
                        {"source_id": source_id, "status": "already_tracked"},
                    )
                    continue

                title = raw.get("title") or "(no title)"

                committees_field = raw.get("committees")
                committee_name = ""
                if isinstance(committees_field, list) and committees_field:
                    names = [
                        c.get("name")
                        for c in committees_field
                        if isinstance(c, dict) and c.get("name")
                    ]
                    committee_name = "; ".join(names)
                elif isinstance(committees_field, dict):
                    committee_name = committees_field.get("name") or ""
                if not committee_name:
                    committee_name = f"{chamber} Committee" if chamber else "Unknown Committee"

                hearing_url = raw.get("url") or raw.get("uri") or None

                testimony = CongressionalTestimony(
                    source_id=source_id,
                    committee=committee_name,
                    title=str(title),
                    testimony_date=_parse_dt(raw.get("date")),
                    source_url=hearing_url,
                )
                session.add(testimony)
                await session.flush()
                results.append({"source_id": source_id, "status": "inserted"})

            await session.commit()
        return results

    # ── 6. Nominations → PersonnelAction ──────────────────────────────

    async def _poll_nominations(self, client: httpx.AsyncClient) -> list[dict]:
        congress = _current_congress()
        payload = await self._api_get(client, f"/nomination/{congress}")
        nominations = payload.get("nominations")
        if not isinstance(nominations, list):
            return []

        results: list[dict] = []
        async with async_session() as session:
            for raw in nominations:
                if not isinstance(raw, dict):
                    continue

                number = raw.get("number")
                if number is None:
                    continue

                part = raw.get("partNumber") or "00"
                source_id = f"congress:nomination:{congress}-{number}-{part}"

                exists = await session.execute(
                    select(PersonnelAction.id)
                    .where(PersonnelAction.source_id == source_id)
                    .limit(1),
                )
                if exists.scalar_one_or_none() is not None:
                    results.append(
                        {"source_id": source_id, "status": "already_tracked"},
                    )
                    continue

                description = raw.get("description") or ""
                org_name = raw.get("organization") or "Executive Branch"
                org = await self._find_or_create_org(session, org_name)

                person_name = (
                    description.split(",")[0].strip() if description else "Unknown"
                ) or "Unknown"

                received = _parse_dt(raw.get("receivedDate"))
                action_date = received
                action_text: str | None = None
                latest = raw.get("latestAction")
                if isinstance(latest, dict):
                    action_text = latest.get("text") or latest.get("description")
                    la_dt = _parse_dt(latest.get("actionDate"))
                    if la_dt:
                        action_date = la_dt

                action = PersonnelAction(
                    organization_id=org.id,
                    source_id=source_id,
                    action_type="nomination",
                    person_name=person_name,
                    title=description[:300] if description else None,
                    summary=action_text,
                    action_date=action_date,
                    source_url=raw.get("url") or raw.get("uri") or None,
                )
                session.add(action)
                await session.flush()
                results.append({"source_id": source_id, "status": "inserted"})

            await session.commit()
        return results

    # ── 7. Treaties → ExecutiveOrder (status="treaty") ────────────────

    async def _poll_treaties(self, client: httpx.AsyncClient) -> list[dict]:
        payload = await self._api_get(client, "/treaty")
        treaties = payload.get("treaties")
        if not isinstance(treaties, list):
            return []

        results: list[dict] = []
        async with async_session() as session:
            federal_id = await self._federal_id(session)
            if federal_id is None:
                logger.error('Jurisdiction "US" not found')
                return []

            for raw in treaties:
                if not isinstance(raw, dict):
                    continue

                congress = raw.get("congress") or raw.get("congressReceived")
                number = raw.get("number") or raw.get("treatyNum")
                if congress is None or number is None:
                    continue

                source_id = f"congress:treaty:{congress}-{number}"
                exists = await session.execute(
                    select(ExecutiveOrder.id)
                    .where(ExecutiveOrder.source_id == source_id)
                    .limit(1),
                )
                if exists.scalar_one_or_none() is not None:
                    results.append(
                        {"source_id": source_id, "status": "already_tracked"},
                    )
                    continue

                topic = raw.get("topic") or raw.get("title") or "(no title)"
                transmitted = _parse_dt(
                    raw.get("transmittedDate") or raw.get("dateTransmitted"),
                )

                summary: str | None = None
                parts = raw.get("parts")
                if isinstance(parts, list) and parts:
                    summaries = [
                        p.get("summary")
                        for p in parts
                        if isinstance(p, dict) and p.get("summary")
                    ]
                    if summaries:
                        summary = "\n".join(summaries)

                eo = ExecutiveOrder(
                    jurisdiction_id=federal_id,
                    source_id=source_id,
                    order_number=f"Treaty {number}",
                    title=str(topic),
                    summary=summary,
                    signing_date=transmitted,
                    status="treaty",
                    full_text_url=raw.get("url") or raw.get("uri") or None,
                )
                session.add(eo)
                await session.flush()
                results.append({"source_id": source_id, "status": "inserted"})

            await session.commit()
        return results

    # ── 8. Congressional Record → PressEvent ──────────────────────────

    async def _poll_congressional_record(
        self,
        client: httpx.AsyncClient,
    ) -> list[dict]:
        payload = await self._api_get(client, "/congressional-record")

        wrapper = payload.get("Results") or payload
        issues = (
            wrapper.get("Issues")
            or wrapper.get("congressionalRecord")
            or wrapper.get("dailyCongressionalRecord")
        )
        if not isinstance(issues, list):
            return []

        results: list[dict] = []
        async with async_session() as session:
            federal_id = await self._federal_id(session)

            for raw in issues:
                if not isinstance(raw, dict):
                    continue

                issue_date = raw.get("issueDate") or raw.get("date") or ""
                vol = raw.get("volumeNumber") or ""
                iss = raw.get("issueNumber") or ""
                source_id = (
                    f"congress:record:{issue_date}"
                    if issue_date
                    else f"congress:record:v{vol}-n{iss}"
                )

                exists = await session.execute(
                    select(PressEvent.id)
                    .where(PressEvent.source_id == source_id)
                    .limit(1),
                )
                if exists.scalar_one_or_none() is not None:
                    results.append(
                        {"source_id": source_id, "status": "already_tracked"},
                    )
                    continue

                title = (
                    f"Congressional Record — Vol. {vol}, No. {iss}"
                    if vol
                    else f"Congressional Record — {issue_date}"
                )

                url = self._extract_record_url(raw)

                event = PressEvent(
                    jurisdiction_id=federal_id,
                    source="Congressional Record",
                    event_type="congressional_record",
                    title=title,
                    published_at=_parse_dt(issue_date) if issue_date else None,
                    url=url,
                    source_id=source_id,
                )
                session.add(event)
                await session.flush()
                results.append({"source_id": source_id, "status": "inserted"})

            await session.commit()
        return results

    @staticmethod
    def _extract_record_url(raw: dict[str, Any]) -> str | None:
        links = raw.get("Links") or raw.get("links") or {}
        if isinstance(links, dict):
            for section in ("fullRecord", "dailyDigest", "entireIssue"):
                sec = links.get(section)
                if isinstance(sec, dict):
                    hit = sec.get("htm") or sec.get("pdf")
                    if hit:
                        return hit
                elif isinstance(sec, str):
                    return sec

        cr_items = raw.get("congressionalRecord")
        if isinstance(cr_items, list) and cr_items:
            first = cr_items[0]
            if isinstance(first, dict):
                nested = first.get("links") or first.get("Links") or {}
                if isinstance(nested, dict):
                    for section in ("fullRecord", "dailyDigest"):
                        sec = nested.get(section)
                        if isinstance(sec, dict):
                            hit = sec.get("htm") or sec.get("pdf")
                            if hit:
                                return hit
        return None
