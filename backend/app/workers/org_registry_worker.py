from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import httpx
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.organization import Organization, OrganizationFeed
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

FEDERAL_REGISTER_AGENCIES_URL = "https://www.federalregister.gov/api/v1/agencies"

MILITARY_SHORT_NAMES = frozenset({"ARMY", "USN", "USAF"})
INTEL_SHORT_NAMES = frozenset({"CIA", "NSA", "ODNI", "DIA", "NGA"})


def _infer_org_type(name: str, short_name: str | None) -> str:
    if "Department" in name:
        return "executive_department"
    sn = (short_name or "").strip()
    if sn in MILITARY_SHORT_NAMES:
        return "military_branch"
    if sn in INTEL_SHORT_NAMES:
        return "intel_community"
    return "independent_agency"


def _logo_url(logo: Any) -> str | None:
    if logo is None:
        return None
    if isinstance(logo, dict):
        return (
            logo.get("medium_url")
            or logo.get("small_url")
            or logo.get("thumb_url")
        )
    return None


class OrgRegistryWorker(BaseWorker):
    def get_source_name(self) -> str:
        return "org_registry"

    async def get_schedule(self) -> str:
        return "weekly"

    async def poll(self) -> list[dict]:
        summary: list[dict] = []
        async with async_session() as session:
            try:
                summary.append(await self._sync_federal_register(session))
                summary.append(await self._insert_hardcoded(session))
                summary.append(await self._merge_govman_xml(session))
                summary.append(await self._enrich_from_usaspending(session))
                summary.append(await self._seed_feeds(session))
                await session.commit()
            except Exception:
                await session.rollback()
                logger.exception("org_registry poll failed")
                raise
        return summary

    async def _sync_federal_register(self, session: AsyncSession) -> dict:
        out: dict[str, Any] = {"step": "federal_register", "upserted": 0, "parents_linked": 0}
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.get(FEDERAL_REGISTER_AGENCIES_URL)
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            logger.exception("Federal Register agencies request failed: %s", exc)
            raise

        if not isinstance(payload, list):
            logger.error(
                "Unexpected Federal Register agencies payload type: %s",
                type(payload).__name__,
            )
            out["error"] = "unexpected_payload_shape"
            return out

        fr_id_to_org: dict[int, Organization] = {}

        for agency in payload:
            if not isinstance(agency, dict):
                continue
            fr_id = agency.get("id")
            if fr_id is None:
                continue
            name = agency.get("name") or ""
            short_name = agency.get("short_name")
            stmt = select(Organization).where(
                Organization.federal_register_id == fr_id,
            )
            result = await session.execute(stmt)
            org = result.scalar_one_or_none()
            if org is None:
                org = Organization(federal_register_id=fr_id)
                session.add(org)
                out["upserted"] += 1
            org.name = name
            org.abbreviation = short_name if short_name else None
            org.description = agency.get("description")
            org.website_url = agency.get("url")
            org.logo_url = _logo_url(agency.get("logo"))
            org.org_type = _infer_org_type(name, short_name)
            org.parent_id = None
            fr_id_to_org[fr_id] = org

        await session.flush()

        for agency in payload:
            if not isinstance(agency, dict):
                continue
            fr_id = agency.get("id")
            parent_fr_id = agency.get("parent_id")
            if fr_id is None or parent_fr_id is None:
                continue
            child = fr_id_to_org.get(fr_id)
            parent = fr_id_to_org.get(int(parent_fr_id))
            if child is None or parent is None:
                continue
            child.parent_id = parent.id
            out["parents_linked"] += 1

        return out

    async def _insert_hardcoded(self, session: AsyncSession) -> dict:
        result: dict[str, Any] = {"step": "hardcoded_orgs", "inserted": []}

        async def _exists(name: str) -> bool:
            r = await session.execute(
                select(Organization.id).where(Organization.name == name).limit(1),
            )
            return r.scalar_one_or_none() is not None

        async def _find_usaf() -> Organization | None:
            for stmt in (
                select(Organization).where(Organization.abbreviation == "USAF"),
                select(Organization).where(
                    Organization.name.ilike("%Department of the Air Force%"),
                ),
            ):
                r = await session.execute(stmt.limit(1))
                o = r.scalar_one_or_none()
                if o is not None:
                    return o
            return None

        async def _find_dod() -> Organization | None:
            for stmt in (
                select(Organization).where(Organization.abbreviation == "DOD"),
                select(Organization).where(
                    Organization.name.ilike("%Department of Defense%"),
                ),
            ):
                r = await session.execute(stmt.limit(1))
                o = r.scalar_one_or_none()
                if o is not None:
                    return o
            return None

        async def _find_navy() -> Organization | None:
            for stmt in (
                select(Organization).where(Organization.abbreviation == "USN"),
                select(Organization).where(
                    Organization.name.ilike("%Department of the Navy%"),
                ),
            ):
                r = await session.execute(stmt.limit(1))
                o = r.scalar_one_or_none()
                if o is not None:
                    return o
            return None

        if not await _exists("United States Space Force"):
            parent = await _find_usaf()
            if parent is not None:
                session.add(
                    Organization(
                        name="United States Space Force",
                        abbreviation="USSF",
                        org_type="military_branch",
                        website_url="https://www.spaceforce.mil",
                        parent_id=parent.id,
                    ),
                )
                result["inserted"].append("United States Space Force")
            else:
                logger.warning(
                    "Could not insert Space Force: parent Air Force org not found",
                )

        if not await _exists("National Reconnaissance Office"):
            parent = await _find_dod()
            if parent is not None:
                session.add(
                    Organization(
                        name="National Reconnaissance Office",
                        abbreviation="NRO",
                        org_type="intel_community",
                        website_url="https://www.nro.gov",
                        parent_id=parent.id,
                    ),
                )
                result["inserted"].append("National Reconnaissance Office")
            else:
                logger.warning(
                    "Could not insert NRO: parent DoD org not found",
                )

        if not await _exists("United States Marine Corps"):
            parent = await _find_navy()
            if parent is not None:
                session.add(
                    Organization(
                        name="United States Marine Corps",
                        abbreviation="USMC",
                        org_type="military_branch",
                        website_url="https://www.marines.mil",
                        parent_id=parent.id,
                    ),
                )
                result["inserted"].append("United States Marine Corps")
            else:
                logger.warning(
                    "Could not insert USMC: parent Navy org not found",
                )

        await session.flush()
        return result

    async def _merge_govman_xml(self, session: AsyncSession) -> dict:
        # TODO: Download Government Manual XML from govinfo.gov and merge entity metadata.
        logger.info("Government Manual XML merge not yet implemented")
        return {"step": "govman_xml", "status": "not_implemented"}

    async def _enrich_from_usaspending(self, session: AsyncSession) -> dict:
        logger.info("USAspending enrichment not yet implemented")
        return {"step": "usaspending", "status": "not_implemented"}

    async def _seed_feeds(self, session: AsyncSession) -> dict:
        out: dict[str, Any] = {"step": "feed_seeding", "feeds_added": 0, "skipped": []}
        seed_path = Path(__file__).resolve().parent / "org_feed_seed.yaml"
        try:
            raw = seed_path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.error("Could not read org feed seed file %s: %s", seed_path, exc)
            out["error"] = "seed_file_unreadable"
            return out

        data = yaml.safe_load(raw) or {}
        feeds_block = data.get("feeds") or {}
        if not isinstance(feeds_block, dict):
            out["error"] = "invalid_feeds_shape"
            return out

        for abbrev, entries in feeds_block.items():
            if not isinstance(abbrev, str):
                continue
            org_result = await session.execute(
                select(Organization).where(Organization.abbreviation == abbrev).limit(1),
            )
            org = org_result.scalar_one_or_none()
            if org is None:
                out["skipped"].append(
                    {"abbreviation": abbrev, "reason": "organization_not_found"},
                )
                logger.warning(
                    "Feed seed: no organization with abbreviation %s",
                    abbrev,
                )
                continue

            if not isinstance(entries, list):
                continue

            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                url = entry.get("url")
                if not url or not isinstance(url, str):
                    continue
                exists = await session.execute(
                    select(OrganizationFeed.id).where(
                        OrganizationFeed.organization_id == org.id,
                        OrganizationFeed.feed_url == url,
                    ).limit(1),
                )
                if exists.scalar_one_or_none() is not None:
                    continue
                feed_type = entry.get("feed_type") or "rss"
                content_type = entry.get("content_type") or "press"
                poll_min = entry.get("poll_interval_minutes")
                if not isinstance(poll_min, int):
                    poll_min = 30
                session.add(
                    OrganizationFeed(
                        organization_id=org.id,
                        feed_url=url,
                        feed_type=str(feed_type),
                        content_type=str(content_type),
                        poll_interval_minutes=poll_min,
                    ),
                )
                out["feeds_added"] += 1

        await session.flush()
        return out
