"""SAM.gov exhaustive API worker -- Opportunities, Entity Management,
Exclusions, and Federal Hierarchy endpoints."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session
from app.dateutils import parse_html_event_date
from app.models.contract_award import ContractAward
from app.models.jurisdiction import Jurisdiction
from app.models.organization import Organization
from app.models.press_event import PressEvent
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

SAM_OPPORTUNITIES_URL = "https://api.sam.gov/opportunities/v2/search"
SAM_ENTITY_MGMT_URL = "https://api.sam.gov/entity-information/v3/entities"
SAM_EXCLUSIONS_URL = "https://api.sam.gov/entity-information/v4/exclusions"
SAM_FED_HIERARCHY_URL = "https://api.sam.gov/prod/federalorganizations/v1/orgs"


class SamContractsWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "sam_contracts"

    async def get_schedule(self) -> str:
        return "interval_minutes=360"

    async def _sam_request(
        self,
        client: httpx.AsyncClient,
        url: str,
        params: dict,
        label: str,
        max_retries: int = 3,
    ) -> dict | None:
        for attempt in range(max_retries):
            try:
                resp = await client.get(url, params=params)
                if resp.status_code == 429:
                    wait = 2 ** (attempt + 2)
                    logger.warning(
                        "SAM.gov %s rate limited (429). Retry %d/%d in %ds",
                        label, attempt + 1, max_retries, wait,
                    )
                    await asyncio.sleep(wait)
                    continue
                resp.raise_for_status()
                ct = resp.headers.get("content-type", "")
                if "json" not in ct:
                    logger.error("SAM.gov %s returned non-JSON content-type: %s", label, ct)
                    return None
                return resp.json()
            except httpx.HTTPStatusError as exc:
                safe_url = str(exc.request.url).split("?")[0]
                logger.error(
                    "SAM.gov %s HTTP %s (attempt %d) — %s",
                    label, exc.response.status_code, attempt + 1, safe_url,
                )
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** (attempt + 1))
            except httpx.RequestError as exc:
                safe_url = str(exc.request.url).split("?")[0] if exc.request else url
                logger.error(
                    "SAM.gov %s connection error (attempt %d) — %s: %s",
                    label, attempt + 1, safe_url, type(exc).__name__,
                )
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** (attempt + 1))
        return None

    async def poll(self) -> list[dict]:
        api_key = settings.sam_gov_api_key
        if not api_key:
            logger.warning("No SAM.gov API key configured; skipping poll")
            return []

        results: list[dict] = []

        async with httpx.AsyncClient(timeout=60.0) as client:
            opp_results = await self._poll_opportunities(client, api_key)
            results.extend(opp_results)

            await asyncio.sleep(2.0)

            entity_results = await self._poll_entity_management(client, api_key)
            results.extend(entity_results)

            await asyncio.sleep(2.0)

            exclusion_results = await self._poll_exclusions(client, api_key)
            results.extend(exclusion_results)

            await asyncio.sleep(2.0)

            hierarchy_results = await self._poll_federal_hierarchy(client, api_key)
            results.extend(hierarchy_results)

        return results

    # ------------------------------------------------------------------
    # 1. Opportunities API  →  ContractAward
    # ------------------------------------------------------------------

    async def _poll_opportunities(
        self,
        client: httpx.AsyncClient,
        api_key: str,
    ) -> list[dict]:
        params = {
            "api_key": api_key,
            "postedFrom": _thirty_days_ago(),
            "postedTo": _today(),
            "limit": "25",
            "offset": "0",
            "ptype": "a",
        }

        payload = await self._sam_request(client, SAM_OPPORTUNITIES_URL, params, "Opportunities")
        if payload is None:
            return []

        opportunities = payload.get("opportunitiesData", [])
        if not isinstance(opportunities, list):
            logger.error("Unexpected Opportunities payload structure")
            return []

        summaries: list[dict] = []

        async with async_session() as session:
            for opp in opportunities:
                if not isinstance(opp, dict):
                    continue

                notice_id = opp.get("noticeId")
                if not notice_id:
                    continue

                source_id = f"sam_gov:{notice_id}"

                if await _source_id_exists(session, ContractAward, source_id):
                    summaries.append({"source_id": source_id, "status": "exists"})
                    continue

                title = opp.get("title", "(untitled)")
                description = opp.get("description")

                award_data = opp.get("award") if isinstance(opp.get("award"), dict) else {}
                awardee_data = (
                    award_data.get("awardee")
                    if isinstance(award_data.get("awardee"), dict)
                    else {}
                )
                vendor = (
                    awardee_data.get("name")
                    or opp.get("awardee")  # legacy fallback
                )

                amount_str = award_data.get("amount") if award_data else None
                amount_cents = _parse_amount(amount_str) if amount_str else None

                # Truthful date semantics:
                # - `postedDate` (top-level) = when SAM listed the notice (solicitation post)
                # - `award.date` (canonical, GSA OpenAPI spec) or `award.awardDate`
                #   (undocumented alias seen in production responses) = when contract was awarded
                # SAM v2 search returns BOTH for award notices; we keep them in distinct columns.
                raw_award_date = (
                    award_data.get("date")
                    or award_data.get("awardDate")
                )
                award_date = _parse_date(raw_award_date)

                raw_posted_date = (
                    opp.get("postedDate")
                    or opp.get("posted_date")  # snake_case fallback
                )
                posted_date = _parse_date(raw_posted_date)

                # Diagnostic: log when a freshly-inserted award is missing posted_date
                # so we can confirm whether SAM actually omitted it or our parser failed.
                if posted_date is None:
                    logger.warning(
                        "SAM opportunity %s missing postedDate; raw=%r top-level keys=%s",
                        notice_id,
                        raw_posted_date,
                        sorted(opp.keys()),
                    )
                piid = opp.get("solicitationNumber")
                source_url = (
                    opp.get("uiLink")
                    or f"https://sam.gov/opp/{notice_id}/view"
                )

                org_name = opp.get("subtierAgency") or opp.get("department")
                org_id = await _resolve_org_id(session, org_name)

                contract = ContractAward(
                    organization_id=org_id,
                    source_id=source_id,
                    contract_number=piid,
                    title=str(title),
                    summary=description[:2000] if description else None,
                    vendor=vendor,
                    amount_cents=amount_cents,
                    award_date=award_date,
                    posted_date=posted_date,
                    piid=piid,
                    source_url=source_url,
                )
                session.add(contract)
                summaries.append({"source_id": source_id, "status": "inserted"})

            if summaries:
                await session.commit()

        return summaries

    # ------------------------------------------------------------------
    # 2. Entity Management API  →  PressEvent (entity_registration)
    # ------------------------------------------------------------------

    async def _poll_entity_management(
        self,
        client: httpx.AsyncClient,
        api_key: str,
    ) -> list[dict]:
        params = {
            "api_key": api_key,
            "registrationStatus": "A",
            "updateDateFrom": _thirty_days_ago(),
            "updateDateTo": _today(),
            "purposeOfRegistrationCode": "Z2",
            "includeSections": "entityRegistration,coreData",
            "page": "0",
            "size": "25",
        }

        payload = await self._sam_request(client, SAM_ENTITY_MGMT_URL, params, "Entity Management")
        if payload is None:
            return []

        entities = payload.get("entityData", [])
        if not isinstance(entities, list):
            logger.error("Unexpected Entity Management payload structure")
            return []

        summaries: list[dict] = []
        jurisdiction_id = await _get_us_jurisdiction_id()

        async with async_session() as session:
            for entity in entities:
                if not isinstance(entity, dict):
                    continue

                reg = entity.get("entityRegistration", {})
                if not isinstance(reg, dict):
                    continue

                uei = reg.get("ueiSAM") or reg.get("ueiDUNS")
                if not uei:
                    continue

                source_id = f"sam_entity:{uei}"

                if await _source_id_exists(session, PressEvent, source_id):
                    summaries.append({"source_id": source_id, "status": "exists"})
                    continue

                legal_name = reg.get("legalBusinessName", "(unknown entity)")
                status = reg.get("registrationStatus", "")
                cage_code = reg.get("cageCode", "")
                activation_date = _parse_date(reg.get("activationDate"))
                registration_date = _parse_date(reg.get("registrationDate"))

                summary_parts = [f"Entity: {legal_name}"]
                if cage_code:
                    summary_parts.append(f"CAGE: {cage_code}")
                summary_parts.append(f"Status: {status}")
                purpose_desc = reg.get("purposeOfRegistrationDesc")
                if purpose_desc:
                    summary_parts.append(f"Purpose: {purpose_desc}")

                core = entity.get("coreData", {})
                if isinstance(core, dict):
                    phys = core.get("physicalAddress", {})
                    if isinstance(phys, dict):
                        city = phys.get("city", "")
                        state = phys.get("stateOrProvinceCode", "")
                        if city or state:
                            summary_parts.append(
                                f"Location: {', '.join(p for p in (city, state) if p)}"
                            )

                org_id = await _resolve_org_id(session, legal_name)

                event = PressEvent(
                    jurisdiction_id=jurisdiction_id,
                    organization_id=org_id,
                    source="sam.gov",
                    event_type="entity_registration",
                    title=f"SAM.gov Entity Registration: {legal_name}",
                    summary=" | ".join(summary_parts),
                    published_at=activation_date or registration_date,
                    url=f"https://sam.gov/entity/{uei}/coreData",
                    source_id=source_id,
                )
                session.add(event)
                summaries.append({"source_id": source_id, "status": "inserted"})

            if summaries:
                await session.commit()

        return summaries

    # ------------------------------------------------------------------
    # 3. Exclusions API  →  PressEvent (exclusion)
    # ------------------------------------------------------------------

    async def _poll_exclusions(
        self,
        client: httpx.AsyncClient,
        api_key: str,
    ) -> list[dict]:
        params = {
            "api_key": api_key,
            "updateDateFrom": _thirty_days_ago(),
            "updateDateTo": _today(),
            "limit": "25",
            "offset": "0",
        }

        payload = await self._sam_request(client, SAM_EXCLUSIONS_URL, params, "Exclusions")
        if payload is None:
            return []

        exclusions = (
            payload.get("results")
            or payload.get("excludedEntity")
            or []
        )
        if not isinstance(exclusions, list):
            logger.error("Unexpected Exclusions payload structure")
            return []

        summaries: list[dict] = []
        jurisdiction_id = await _get_us_jurisdiction_id()

        async with async_session() as session:
            for exc in exclusions:
                if not isinstance(exc, dict):
                    continue

                entity_name = exc.get("name") or exc.get("firm") or ""
                uei = exc.get("ueiSAM") or exc.get("ueiDUNS") or ""
                activate_date_raw = exc.get("activateDate") or exc.get("createDate") or ""

                if not entity_name and not uei:
                    continue

                dedup_key = uei or f"{entity_name}_{activate_date_raw}"
                source_id = f"sam_exclusion:{dedup_key}"

                if await _source_id_exists(session, PressEvent, source_id):
                    summaries.append({"source_id": source_id, "status": "exists"})
                    continue

                exclusion_type = exc.get("exclusionType", "Unknown")
                classification = exc.get("classificationType", "")
                excluding_agency = exc.get("excludingAgencyName", "")
                termination_date_raw = exc.get("terminationDate", "")

                activate_date = _parse_date(activate_date_raw)

                summary_parts = [f"Entity: {entity_name}"]
                if classification:
                    summary_parts.append(f"Classification: {classification}")
                summary_parts.append(f"Exclusion Type: {exclusion_type}")
                if excluding_agency:
                    summary_parts.append(f"Excluding Agency: {excluding_agency}")
                if activate_date_raw:
                    summary_parts.append(f"Active Date: {activate_date_raw}")
                if termination_date_raw:
                    summary_parts.append(f"Termination Date: {termination_date_raw}")

                org_id = await _resolve_org_id(session, entity_name)

                event = PressEvent(
                    jurisdiction_id=jurisdiction_id,
                    organization_id=org_id,
                    source="sam.gov",
                    event_type="exclusion",
                    title=f"SAM.gov Exclusion: {entity_name}",
                    summary=" | ".join(summary_parts),
                    published_at=activate_date,
                    url=(
                        f"https://sam.gov/entity/{uei}/exclusions"
                        if uei
                        else "https://sam.gov/search/?index=excl"
                    ),
                    source_id=source_id,
                )
                session.add(event)
                summaries.append({"source_id": source_id, "status": "inserted"})

            if summaries:
                await session.commit()

        return summaries

    # ------------------------------------------------------------------
    # 4. Federal Hierarchy API  →  enrich Organization
    # ------------------------------------------------------------------

    async def _poll_federal_hierarchy(
        self,
        client: httpx.AsyncClient,
        api_key: str,
    ) -> list[dict]:
        params = {
            "api_key": api_key,
            "status": "ACTIVE",
            "limit": "100",
            "offset": "0",
        }

        payload = await self._sam_request(client, SAM_FED_HIERARCHY_URL, params, "Federal Hierarchy")
        if payload is None:
            return []

        org_list = payload.get("orgList", [])
        if not isinstance(org_list, list):
            logger.error("Unexpected Federal Hierarchy payload structure")
            return []

        hierarchy_map: dict[str, dict] = {}
        for entry in org_list:
            if not isinstance(entry, dict):
                continue
            name = entry.get("fhorgname")
            if name:
                hierarchy_map[name.strip().upper()] = entry

        summaries: list[dict] = []

        async with async_session() as session:
            result = await session.execute(
                select(Organization).where(Organization.is_active.is_(True))
            )
            db_orgs = result.scalars().all()

            for db_org in db_orgs:
                matched = hierarchy_map.get(db_org.name.strip().upper())
                if not matched:
                    continue

                updated = False

                fh_abbr = (
                    matched.get("fhorgabbreviation")
                    or matched.get("abbreviation")
                )
                if fh_abbr and db_org.abbreviation != fh_abbr:
                    db_org.abbreviation = fh_abbr
                    updated = True

                parent_history = matched.get("fhorgparenthistory", [])
                if isinstance(parent_history, list) and parent_history:
                    parent_info = parent_history[0]
                    if isinstance(parent_info, dict):
                        parent_name = parent_info.get("fhparentorgname")
                        if parent_name:
                            parent_result = await session.execute(
                                select(Organization.id)
                                .where(Organization.name.ilike(parent_name))
                                .limit(1)
                            )
                            parent_id = parent_result.scalar_one_or_none()
                            if (
                                parent_id
                                and parent_id != db_org.id
                                and db_org.parent_id != parent_id
                            ):
                                db_org.parent_id = parent_id
                                updated = True

                if updated:
                    summaries.append({
                        "org_id": db_org.id,
                        "org_name": db_org.name,
                        "status": "enriched",
                    })

            if summaries:
                await session.commit()

        return summaries


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------


async def _source_id_exists(
    session: AsyncSession,
    model: type[ContractAward] | type[PressEvent],
    source_id: str,
) -> bool:
    result = await session.execute(
        select(model.id).where(model.source_id == source_id).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def _resolve_org_id(
    session: AsyncSession,
    org_name: str | None,
) -> int | None:
    if not org_name:
        return None
    result = await session.execute(
        select(Organization.id)
        .where(Organization.name == org_name)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _get_us_jurisdiction_id() -> int | None:
    async with async_session() as session:
        result = await session.execute(
            select(Jurisdiction.id)
            .where(Jurisdiction.abbreviation == "US")
            .limit(1)
        )
        return result.scalar_one_or_none()


def _today() -> str:
    return datetime.utcnow().strftime("%m/%d/%Y")


def _thirty_days_ago() -> str:
    return (datetime.utcnow() - timedelta(days=30)).strftime("%m/%d/%Y")


def _parse_date(val: str | None) -> datetime | None:
    """SAM.gov mixes MM/DD/YYYY (postedDate) with ISO (registrationDate)."""
    if not val:
        return None
    return parse_html_event_date(
        val,
        ("%m/%d/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"),
    )


def _parse_amount(val: str | int | float | None) -> int | None:
    if val is None:
        return None
    try:
        return int(float(str(val).replace(",", "").replace("$", "")) * 100)
    except (ValueError, TypeError):
        return None
