"""CourtListener API worker -- exhaustive federal court data (5,000 req/hr).

Polls seven endpoint groups per cycle:
  1. Courts       – metadata cache for enriching other records
  2. Clusters     – court decision groupings  -> JudicialDecision
  3. Opinions     – individual opinion texts   -> JudicialDecision
  4. Dockets      – active federal case dockets -> JudicialDecision
  5. Audio        – oral-argument recordings   -> Interview
  6. People+Pos.  – judge biographical data    -> Official
  7. Fin. Discl.  – judge financial disclosures -> PressEvent
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.dateutils import parse_iso_event_date
from app.models.interview import Interview
from app.models.judicial_decision import JudicialDecision
from app.models.jurisdiction import Jurisdiction
from app.models.official import Official
from app.models.press_event import PressEvent
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

API_BASE = "https://www.courtlistener.com/api/rest/v4/"
PAGE_SIZE = 100
INTER_GROUP_DELAY = 1.0


class CourtListenerWorker(BaseWorker):

    def get_source_name(self) -> str:
        return "courtlistener"

    async def get_schedule(self) -> str:
        return "interval_minutes=30"

    async def poll(self) -> list[dict]:
        token = settings.courtlistener_token
        if not token:
            logger.warning("No CourtListener token configured; skipping poll")
            return []

        headers = {"Authorization": f"Token {token}"}

        async with async_session() as session:
            row = await session.execute(
                select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US")
            )
            federal_id = row.scalar_one_or_none()
            if federal_id is None:
                logger.error('Jurisdiction "US" not found; aborting CourtListener poll')
                return []

        results: list[dict] = []

        async with httpx.AsyncClient(timeout=60.0, headers=headers) as client:
            court_map = await self._poll_courts(client)
            await asyncio.sleep(INTER_GROUP_DELAY)

            for group_fn in (
                self._poll_clusters,
                self._poll_opinions,
                self._poll_dockets,
            ):
                group_results = await group_fn(client, federal_id, court_map)
                results.extend(group_results)
                await asyncio.sleep(INTER_GROUP_DELAY)

            for group_fn_simple in (
                self._poll_audio,
                self._poll_people,
                self._poll_financial_disclosures,
            ):
                group_results = await group_fn_simple(client, federal_id)
                results.extend(group_results)
                await asyncio.sleep(INTER_GROUP_DELAY)

        logger.info(
            "CourtListener poll complete: %d total results (%d inserted)",
            len(results),
            sum(1 for r in results if r.get("status") == "inserted"),
        )
        return results

    # ------------------------------------------------------------------ #
    # Courts  (enrichment cache — not persisted to its own table)
    # ------------------------------------------------------------------ #

    async def _poll_courts(
        self,
        client: httpx.AsyncClient,
    ) -> dict[str, str]:
        court_map: dict[str, str] = {}
        try:
            resp = await client.get(
                f"{API_BASE}courts/",
                params={"page_size": "200"},
            )
            resp.raise_for_status()
            for court in resp.json().get("results", []):
                court_id = court.get("id", "")
                short = (
                    court.get("short_name")
                    or court.get("full_name")
                    or court_id
                )
                if court_id:
                    court_map[court_id] = short
                    court_map[f"{API_BASE}courts/{court_id}/"] = short
            logger.info("CourtListener: cached %d courts", len(court_map) // 2)
        except Exception:
            logger.exception("CourtListener: failed to fetch courts metadata")
        return court_map

    # ------------------------------------------------------------------ #
    # Clusters  (court decisions → JudicialDecision)
    # ------------------------------------------------------------------ #

    async def _poll_clusters(
        self,
        client: httpx.AsyncClient,
        federal_id: int,
        court_map: dict[str, str],
    ) -> list[dict]:
        summaries: list[dict] = []
        try:
            resp = await client.get(
                f"{API_BASE}clusters/",
                params={
                    "order_by": "-date_created",
                    "page_size": str(PAGE_SIZE),
                },
            )
            resp.raise_for_status()
            items = resp.json().get("results", [])

            async with async_session() as session:
                for cluster in items:
                    if not isinstance(cluster, dict):
                        continue
                    cluster_id = cluster.get("id")
                    if not cluster_id:
                        continue

                    source_id = f"courtlistener:{cluster_id}"
                    if await _exists(session, JudicialDecision, source_id):
                        summaries.append({"source_id": source_id, "status": "exists"})
                        continue

                    case_name = (
                        cluster.get("case_name")
                        or cluster.get("case_name_short")
                        or "(unnamed)"
                    )
                    court_ref = _normalize_url_ref(cluster.get("court"))
                    court_name = _resolve_court(court_ref, court_map)
                    # CourtListener clusters expose date_filed (when the opinion
                    # was filed with the clerk) and, when known, date_decided
                    # (when the court actually rendered judgment). Prefer the
                    # latter; in many courts they're the same day, but in some
                    # the gap is significant.
                    date_filed = (
                        _parse_naive_dt(cluster.get("date_decided"))
                        or _parse_naive_dt(cluster.get("date_filed"))
                    )

                    jd = JudicialDecision(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        court=court_name,
                        case_number=cluster.get("docket_number"),
                        title=_truncate(str(case_name), 2000),
                        summary=_truncate(
                            cluster.get("syllabus") or cluster.get("headnotes")
                        ),
                        decision_date=date_filed,
                        opinion_type=cluster.get("precedential_status"),
                        opinion_url=f"https://www.courtlistener.com/opinion/{cluster_id}/",
                    )
                    session.add(jd)
                    summaries.append({"source_id": source_id, "status": "inserted"})

                await _commit_if_needed(session, summaries)

            logger.info("CourtListener clusters: %d processed", len(summaries))
        except Exception:
            logger.exception("CourtListener: error polling clusters")
        return summaries

    # ------------------------------------------------------------------ #
    # Opinions  (individual texts → JudicialDecision)
    # ------------------------------------------------------------------ #

    async def _poll_opinions(
        self,
        client: httpx.AsyncClient,
        federal_id: int,
        court_map: dict[str, str],
    ) -> list[dict]:
        summaries: list[dict] = []
        try:
            resp = await client.get(
                f"{API_BASE}opinions/",
                params={
                    "order_by": "-date_created",
                    "page_size": str(PAGE_SIZE),
                },
            )
            resp.raise_for_status()
            items = resp.json().get("results", [])

            async with async_session() as session:
                for opinion in items:
                    if not isinstance(opinion, dict):
                        continue
                    opinion_id = opinion.get("id")
                    if not opinion_id:
                        continue

                    source_id = f"courtlistener:opinion:{opinion_id}"
                    if await _exists(session, JudicialDecision, source_id):
                        summaries.append({"source_id": source_id, "status": "exists"})
                        continue

                    cluster_id = _id_from_url(opinion.get("cluster", ""))
                    opinion_type = opinion.get("type") or None

                    snippet = _html_to_plain(
                        opinion.get("plain_text")
                        or opinion.get("html")
                        or opinion.get("html_lawbox")
                        or opinion.get("html_columbia")
                        or ""
                    )

                    download_url = opinion.get("download_url") or ""
                    page_url = (
                        f"https://www.courtlistener.com/opinion/{cluster_id}/"
                        if cluster_id
                        else download_url
                    )

                    title = f"Opinion {opinion_id}"
                    if cluster_id:
                        title += f" (cluster {cluster_id})"

                    jd = JudicialDecision(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        court=_resolve_court(
                            _normalize_url_ref(opinion.get("court")), court_map
                        ),
                        case_number=None,
                        title=title,
                        summary=_truncate(snippet),
                        decision_date=_parse_naive_dt(
                            opinion.get("date_created")
                        ),
                        opinion_type=opinion_type,
                        opinion_url=_truncate(page_url, 500),
                    )
                    session.add(jd)
                    summaries.append({"source_id": source_id, "status": "inserted"})

                await _commit_if_needed(session, summaries)

            logger.info("CourtListener opinions: %d processed", len(summaries))
        except Exception:
            logger.exception("CourtListener: error polling opinions")
        return summaries

    # ------------------------------------------------------------------ #
    # Dockets  (active federal case dockets → JudicialDecision)
    # ------------------------------------------------------------------ #

    async def _poll_dockets(
        self,
        client: httpx.AsyncClient,
        federal_id: int,
        court_map: dict[str, str],
    ) -> list[dict]:
        summaries: list[dict] = []
        try:
            resp = await client.get(
                f"{API_BASE}dockets/",
                params={
                    "order_by": "-date_modified",
                    "page_size": str(PAGE_SIZE),
                },
            )
            resp.raise_for_status()
            items = resp.json().get("results", [])

            async with async_session() as session:
                for docket in items:
                    if not isinstance(docket, dict):
                        continue
                    docket_id = docket.get("id")
                    if not docket_id:
                        continue

                    source_id = f"courtlistener:docket:{docket_id}"
                    if await _exists(session, JudicialDecision, source_id):
                        summaries.append({"source_id": source_id, "status": "exists"})
                        continue

                    case_name = (
                        docket.get("case_name")
                        or docket.get("case_name_short")
                        or "(unnamed docket)"
                    )
                    court_name = _resolve_court(
                        _normalize_url_ref(docket.get("court")), court_map
                    )
                    docket_number = (
                        docket.get("docket_number")
                        or docket.get("docket_number_core")
                    )
                    date_filed = (
                        _parse_naive_dt(docket.get("date_filed"))
                        or _parse_naive_dt(docket.get("date_created"))
                    )
                    clusters = docket.get("clusters", [])
                    if clusters and isinstance(clusters, list):
                        cluster_id = _id_from_url(str(clusters[0]))
                        opinion_page = (
                            f"https://www.courtlistener.com/opinion/{cluster_id}/"
                            if cluster_id
                            else None
                        )
                    else:
                        opinion_page = None

                    docket_api_url = f"{API_BASE}dockets/{docket_id}/"
                    best_url = opinion_page or docket_api_url

                    jd = JudicialDecision(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        court=court_name,
                        case_number=str(docket_number) if docket_number else None,
                        title=_truncate(str(case_name), 2000),
                        summary=_truncate(
                            docket.get("cause") or docket.get("nature_of_suit")
                        ),
                        decision_date=date_filed,
                        opinion_type="docket",
                        opinion_url=_truncate(best_url, 500),
                    )
                    session.add(jd)
                    summaries.append({"source_id": source_id, "status": "inserted"})

                await _commit_if_needed(session, summaries)

            logger.info("CourtListener dockets: %d processed", len(summaries))
        except Exception:
            logger.exception("CourtListener: error polling dockets")
        return summaries

    # ------------------------------------------------------------------ #
    # Audio  (oral-argument recordings → Interview)
    # ------------------------------------------------------------------ #

    async def _poll_audio(
        self,
        client: httpx.AsyncClient,
        federal_id: int,
    ) -> list[dict]:
        summaries: list[dict] = []
        try:
            resp = await client.get(
                f"{API_BASE}audio/",
                params={
                    "order_by": "-date_created",
                    "page_size": str(PAGE_SIZE),
                },
            )
            resp.raise_for_status()
            items = resp.json().get("results", [])

            async with async_session() as session:
                for audio in items:
                    if not isinstance(audio, dict):
                        continue
                    audio_id = audio.get("id")
                    if not audio_id:
                        continue

                    source_id = f"courtlistener:audio:{audio_id}"
                    if await _exists(session, Interview, source_id):
                        summaries.append({"source_id": source_id, "status": "exists"})
                        continue

                    case_name = (
                        audio.get("case_name")
                        or audio.get("case_name_short")
                        or "(oral argument)"
                    )
                    media_url = (
                        audio.get("download_url")
                        or audio.get("local_path_mp3")
                        or ""
                    )

                    judges_str = audio.get("judges") or ""
                    duration = audio.get("duration")
                    summary_parts: list[str] = []
                    if judges_str:
                        summary_parts.append(f"Judges: {judges_str}")
                    if duration:
                        summary_parts.append(f"Duration: {duration}s")

                    interview = Interview(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        source="courtlistener",
                        title=_truncate(str(case_name), 2000),
                        summary="; ".join(summary_parts) if summary_parts else None,
                        interview_date=_parse_naive_dt(
                            audio.get("date_argued")
                            or audio.get("date_created")
                        ),
                        transcript_url=None,
                        video_url=_truncate(media_url, 500),
                    )
                    session.add(interview)
                    summaries.append({"source_id": source_id, "status": "inserted"})

                await _commit_if_needed(session, summaries)

            logger.info("CourtListener audio: %d processed", len(summaries))
        except Exception:
            logger.exception("CourtListener: error polling audio")
        return summaries

    # ------------------------------------------------------------------ #
    # People + Positions  (judge biographical data → Official)
    # ------------------------------------------------------------------ #

    async def _poll_people(
        self,
        client: httpx.AsyncClient,
        federal_id: int,
    ) -> list[dict]:
        summaries: list[dict] = []
        try:
            resp = await client.get(
                f"{API_BASE}people/",
                params={
                    "order_by": "-date_modified",
                    "page_size": str(PAGE_SIZE),
                },
            )
            resp.raise_for_status()
            people = resp.json().get("results", [])

            await asyncio.sleep(0.5)
            pos_resp = await client.get(
                f"{API_BASE}positions/",
                params={
                    "order_by": "-date_modified",
                    "page_size": str(PAGE_SIZE * 2),
                },
            )
            pos_resp.raise_for_status()
            positions = pos_resp.json().get("results", [])

            person_positions: dict[str, dict] = {}
            for pos in positions:
                person_url = _normalize_url_ref(pos.get("person"))
                if person_url and person_url not in person_positions:
                    person_positions[person_url] = pos

            async with async_session() as session:
                for person in people:
                    if not isinstance(person, dict):
                        continue
                    person_id = person.get("id")
                    if not person_id:
                        continue

                    source_id = f"courtlistener:person:{person_id}"
                    if await _exists(session, Official, source_id):
                        summaries.append({"source_id": source_id, "status": "exists"})
                        continue

                    full_name = _build_person_name(person)

                    person_url = f"{API_BASE}people/{person_id}/"
                    position = person_positions.get(person_url, {})
                    position_title = (
                        position.get("position_type")
                        or position.get("job_title")
                    )

                    party = _extract_party(person)

                    court_slug = _id_from_url(_normalize_url_ref(position.get("court")))

                    official = Official(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        name=full_name[:200],
                        title=(
                            str(position_title)[:200]
                            if position_title
                            else "Judge"
                        ),
                        party=str(party)[:50] if party else None,
                        district=court_slug[:100] if court_slug else None,
                    )
                    session.add(official)
                    summaries.append({"source_id": source_id, "status": "inserted"})

                await _commit_if_needed(session, summaries)

            logger.info("CourtListener people: %d processed", len(summaries))
        except Exception:
            logger.exception("CourtListener: error polling people/positions")
        return summaries

    # ------------------------------------------------------------------ #
    # Financial Disclosures  (→ PressEvent)
    # ------------------------------------------------------------------ #

    async def _poll_financial_disclosures(
        self,
        client: httpx.AsyncClient,
        federal_id: int,
    ) -> list[dict]:
        summaries: list[dict] = []
        try:
            resp = await client.get(
                f"{API_BASE}financial-disclosures/",
                params={
                    "order_by": "-date_created",
                    "page_size": str(PAGE_SIZE),
                },
            )
            resp.raise_for_status()
            items = resp.json().get("results", [])

            async with async_session() as session:
                for disclosure in items:
                    if not isinstance(disclosure, dict):
                        continue
                    disc_id = disclosure.get("id")
                    if not disc_id:
                        continue

                    source_id = f"courtlistener:disclosure:{disc_id}"
                    if await _exists(session, PressEvent, source_id):
                        summaries.append({"source_id": source_id, "status": "exists"})
                        continue

                    year = disclosure.get("year")
                    person_id = _id_from_url(_normalize_url_ref(disclosure.get("person")))

                    title_text = f"Financial Disclosure {year or ''}"
                    if person_id:
                        title_text += f" (Judge ID {person_id})"

                    report_type = disclosure.get("report_type") or ""
                    reviewed = disclosure.get("has_been_reviewed", False)
                    summary_parts: list[str] = []
                    if report_type:
                        summary_parts.append(f"Report type: {report_type}")
                    if reviewed:
                        summary_parts.append("Reviewed")
                    if year:
                        summary_parts.append(f"Year: {year}")

                    pdf_url = (
                        disclosure.get("filepath")
                        or disclosure.get("thumbnail")
                        or ""
                    )

                    pe = PressEvent(
                        jurisdiction_id=federal_id,
                        source_id=source_id,
                        source="courtlistener",
                        event_type="financial_disclosure",
                        title=title_text.strip(),
                        summary=(
                            "; ".join(summary_parts)
                            if summary_parts
                            else None
                        ),
                        published_at=_parse_naive_dt(
                            disclosure.get("date_created")
                        ),
                        url=_truncate(str(pdf_url), 500) if pdf_url else None,
                    )
                    session.add(pe)
                    summaries.append({"source_id": source_id, "status": "inserted"})

                await _commit_if_needed(session, summaries)

            logger.info(
                "CourtListener financial disclosures: %d processed",
                len(summaries),
            )
        except Exception:
            logger.exception(
                "CourtListener: error polling financial disclosures"
            )
        return summaries


# ------------------------------------------------------------------ #
# Private helpers
# ------------------------------------------------------------------ #

_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


async def _exists(
    session,
    model: type,
    source_id: str,
) -> bool:
    result = await session.execute(
        select(model.id).where(model.source_id == source_id).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def _commit_if_needed(
    session,
    summaries: list[dict],
) -> None:
    if any(s.get("status") == "inserted" for s in summaries):
        await session.commit()


def _normalize_url_ref(ref: str | dict | None) -> str:
    """Convert a CourtListener API resource reference to a string URL.

    The API sometimes returns nested dicts instead of URL strings for
    fields like ``person`` and ``court``.
    """
    if ref is None:
        return ""
    if isinstance(ref, str):
        return ref
    if isinstance(ref, dict):
        return ref.get("resource_uri") or ref.get("url") or str(ref.get("id", ""))
    return str(ref)


def _resolve_court(court_ref: str, court_map: dict[str, str]) -> str:
    if not court_ref:
        return "Unknown Court"
    if court_ref in court_map:
        return court_map[court_ref]
    parts = court_ref.rstrip("/").split("/")
    return parts[-1] if parts else "Unknown Court"


def _id_from_url(url: str) -> str | None:
    """Extract the trailing segment from a CL resource URL."""
    if not url:
        return None
    parts = url.rstrip("/").split("/")
    return parts[-1] if parts else None


def _parse_naive_dt(val: str | None) -> datetime | None:
    """Thin wrapper around the shared parser to preserve existing call sites.

    Date-only inputs (``YYYY-MM-DD``) become noon UTC so US/Eastern formatting
    cannot roll back one calendar day.
    """
    return parse_iso_event_date(val)


def _truncate(text: str | None, max_len: int = 2000) -> str | None:
    if not text:
        return None
    return text[:max_len]


def _html_to_plain(html: str) -> str:
    if not html:
        return ""
    text = _TAG_RE.sub(" ", html)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _build_person_name(person: dict) -> str:
    parts = [
        person.get("name_first", ""),
        person.get("name_middle", ""),
        person.get("name_last", ""),
    ]
    name = " ".join(p for p in parts if p)
    suffix = person.get("name_suffix", "")
    if suffix:
        name = f"{name}, {suffix}"
    return name or "(unnamed)"


def _extract_party(person: dict) -> str | None:
    """Pull a party string from the nested political_affiliations list."""
    affiliations = person.get("political_affiliations")
    if not affiliations:
        return None
    if isinstance(affiliations, list) and affiliations:
        first = affiliations[0]
        if isinstance(first, dict):
            return first.get("political_party") or None
        return str(first) if first else None
    if isinstance(affiliations, str):
        return affiliations
    return None
