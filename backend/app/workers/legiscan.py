from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.config import settings
from app.database import async_session
from app.models.bill import Bill, BillAction, BillSponsor
from app.models.jurisdiction import Jurisdiction
from app.models.official import Official
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

API_BASE = "https://api.legiscan.com/"

LEGISCAN_STATUS_MAP: dict[int, str] = {
    0: "n/a",
    1: "introduced",
    2: "engrossed",
    3: "enrolled",
    4: "passed",
    5: "vetoed",
    6: "failed",
}

LEGISCAN_CHAMBER_MAP: dict[str, str] = {
    "H": "House",
    "S": "Senate",
    "J": "Joint",
}

INTER_REQUEST_DELAY = 2.0
MAX_BILL_DETAIL_PER_POLL = 10
MAX_PERSON_PER_POLL = 5
MAX_ROLLCALL_PER_POLL = 5
MAX_MASTERLIST_STATES_PER_POLL = 5
RECENT_SESSIONS_PER_STATE = 2

ALL_STATE_ABBRS = [
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
    "DC",
]

_poll_rotation_index = 0


def _parse_date(value: str | None) -> datetime | None:
    """Parse a date string into a timezone-naive datetime, or None."""
    if not value or value == "0000-00-00":
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _status_text(status_code: int | str | None) -> str:
    if status_code is None:
        return "introduced"
    try:
        return LEGISCAN_STATUS_MAP.get(int(status_code), "introduced")
    except (ValueError, TypeError):
        return "introduced"


def _chamber_text(chamber_code: str | None) -> str | None:
    if not chamber_code:
        return None
    return LEGISCAN_CHAMBER_MAP.get(chamber_code.upper(), chamber_code)


class LegiScanWorker(BaseWorker):
    """Exhaustive LegiScan API worker covering all primary endpoints."""

    def get_source_name(self) -> str:
        return "legiscan"

    async def get_schedule(self) -> str:
        return "30min"

    # ------------------------------------------------------------------
    # Core API caller
    # ------------------------------------------------------------------

    async def _api_call(
        self,
        client: httpx.AsyncClient,
        operation: str,
        **params: Any,
    ) -> dict[str, Any]:
        """Execute a single LegiScan API call and return the JSON body."""
        query: dict[str, Any] = {
            "key": settings.legiscan_api_key,
            "op": operation,
            **params,
        }
        response = await client.get(API_BASE, params=query)
        response.raise_for_status()
        return response.json()

    # ------------------------------------------------------------------
    # Jurisdiction lookup cache
    # ------------------------------------------------------------------

    async def _build_jurisdiction_map(self) -> dict[str, int]:
        """Return {abbreviation_upper: jurisdiction_id} for all jurisdictions."""
        async with async_session() as session:
            rows = (await session.execute(
                select(Jurisdiction.abbreviation, Jurisdiction.id),
            )).all()
        return {abbr.upper(): jid for abbr, jid in rows}

    # ------------------------------------------------------------------
    # 1. getMonitorListRaw — change detection
    # ------------------------------------------------------------------

    async def _fetch_monitor_list(
        self,
        client: httpx.AsyncClient,
    ) -> list[dict[str, Any]]:
        """Fetch the monitor list and return normalized entries."""
        payload = await self._api_call(client, "getMonitorListRaw")
        entries: list[dict[str, Any]] = []

        if payload.get("status") not in (None, "OK", "SUCCESS"):
            logger.warning(
                "LegiScan getMonitorListRaw status: %s", payload.get("status"),
            )
            return entries

        monitorlist = payload.get("monitorlist") or payload.get("monitorList")

        if isinstance(monitorlist, dict):
            for _key, entry in monitorlist.items():
                if isinstance(entry, dict):
                    entries.append({
                        "bill_id": entry.get("bill_id") or entry.get("billid"),
                        "change_hash": entry.get("change_hash") or entry.get("last_action_date"),
                        "state": entry.get("state"),
                        "number": entry.get("number") or entry.get("bill_number"),
                        "session_id": entry.get("session_id"),
                        "title": entry.get("title"),
                    })
        elif isinstance(monitorlist, list):
            for item in monitorlist:
                if isinstance(item, dict):
                    entries.append(item)

        return entries

    # ------------------------------------------------------------------
    # 2. getSessionList — legislative sessions per state
    # ------------------------------------------------------------------

    async def _fetch_session_list(
        self,
        client: httpx.AsyncClient,
        states: set[str],
    ) -> list[dict[str, Any]]:
        """Fetch the 2 most recent sessions for each state in *states*."""
        all_sessions: list[dict[str, Any]] = []

        for state in sorted(states):
            try:
                await asyncio.sleep(INTER_REQUEST_DELAY)
                payload = await self._api_call(client, "getSessionList", state=state)

                if payload.get("status") not in (None, "OK", "SUCCESS"):
                    logger.warning(
                        "LegiScan getSessionList(%s) status: %s",
                        state,
                        payload.get("status"),
                    )
                    continue

                sessions = payload.get("sessions", [])
                if isinstance(sessions, dict):
                    sessions = list(sessions.values())

                sessions.sort(
                    key=lambda s: s.get("year_end", s.get("year_start", 0)),
                    reverse=True,
                )
                for s in sessions[:RECENT_SESSIONS_PER_STATE]:
                    s["_state"] = state
                    all_sessions.append(s)

            except Exception:
                logger.exception("Error fetching session list for state=%s", state)

        return all_sessions

    # ------------------------------------------------------------------
    # 3. getMasterList — full bill listing for a session
    # ------------------------------------------------------------------

    async def _fetch_master_lists(
        self,
        client: httpx.AsyncClient,
        states: list[str],
        jurisdiction_map: dict[str, int],
    ) -> list[dict[str, Any]]:
        """Fetch master bill lists for up to MAX_MASTERLIST_STATES_PER_POLL states.

        First retrieves the latest session_id for each state via getSessionList,
        then pulls the master list for that session.
        """
        results: list[dict[str, Any]] = []
        processed_states = 0

        for state in states:
            if processed_states >= MAX_MASTERLIST_STATES_PER_POLL:
                break
            if state.upper() not in jurisdiction_map:
                continue

            try:
                await asyncio.sleep(INTER_REQUEST_DELAY)
                session_payload = await self._api_call(
                    client, "getSessionList", state=state,
                )
                sessions = session_payload.get("sessions", [])
                if isinstance(sessions, dict):
                    sessions = list(sessions.values())
                if not sessions:
                    continue

                sessions.sort(
                    key=lambda s: s.get("year_end", s.get("year_start", 0)),
                    reverse=True,
                )
                latest_session = sessions[0]
                session_id = latest_session.get("session_id")
                session_name = latest_session.get("session_name", "")

                if not session_id:
                    continue

                await asyncio.sleep(INTER_REQUEST_DELAY)
                master_payload = await self._api_call(
                    client, "getMasterList", id=session_id,
                )

                if master_payload.get("status") not in (None, "OK", "SUCCESS"):
                    logger.warning(
                        "LegiScan getMasterList(%s/%s) status: %s",
                        state,
                        session_id,
                        master_payload.get("status"),
                    )
                    continue

                masterlist = master_payload.get("masterlist", {})
                if isinstance(masterlist, list):
                    masterlist = {str(i): v for i, v in enumerate(masterlist)}

                jurisdiction_id = jurisdiction_map[state.upper()]

                await self._upsert_master_bills(
                    masterlist, jurisdiction_id, session_name, state,
                )

                for _k, bill_entry in masterlist.items():
                    if isinstance(bill_entry, dict) and bill_entry.get("bill_id"):
                        results.append(bill_entry)

                processed_states += 1

            except Exception:
                logger.exception("Error fetching master list for state=%s", state)

        return results

    async def _upsert_master_bills(
        self,
        masterlist: dict[str, Any],
        jurisdiction_id: int,
        session_name: str,
        state: str,
    ) -> None:
        """Upsert basic bill records from the master list into the DB."""
        async with async_session() as db:
            for _key, entry in masterlist.items():
                if not isinstance(entry, dict):
                    continue
                bill_id = entry.get("bill_id")
                if not bill_id:
                    continue

                source_id = f"legiscan:{bill_id}"
                bill_number = entry.get("number", entry.get("bill_number", ""))
                title = entry.get("title", "")
                status = _status_text(entry.get("status"))
                last_action = _parse_date(entry.get("last_action_date"))
                last_action_desc = entry.get("last_action", "")

                stmt = pg_insert(Bill).values(
                    jurisdiction_id=jurisdiction_id,
                    source_id=source_id,
                    bill_number=bill_number,
                    title=title or f"{state} {bill_number}",
                    status=status,
                    last_action_date=last_action,
                    session=session_name,
                ).on_conflict_do_update(
                    index_elements=[Bill.source_id],
                    set_={
                        "title": title or f"{state} {bill_number}",
                        "status": status,
                        "last_action_date": last_action,
                        "session": session_name,
                    },
                )
                await db.execute(stmt)

                if last_action and last_action_desc:
                    existing_bill = (await db.execute(
                        select(Bill.id).where(Bill.source_id == source_id),
                    )).scalar_one_or_none()
                    if existing_bill:
                        existing_action = (await db.execute(
                            select(BillAction.id).where(
                                BillAction.bill_id == existing_bill,
                                BillAction.description == last_action_desc,
                                BillAction.action_date == last_action,
                            ),
                        )).scalar_one_or_none()
                        if not existing_action:
                            db.add(BillAction(
                                bill_id=existing_bill,
                                action_date=last_action,
                                description=last_action_desc,
                            ))

            await db.commit()

    # ------------------------------------------------------------------
    # 4. getBill — detailed bill information
    # ------------------------------------------------------------------

    async def _fetch_bill_details(
        self,
        client: httpx.AsyncClient,
        changed_bills: list[dict[str, Any]],
        jurisdiction_map: dict[str, int],
    ) -> tuple[list[dict[str, Any]], set[int], set[int]]:
        """Fetch full bill details for changed bills.

        Returns (bill_details, sponsor_people_ids, roll_call_ids).
        """
        details: list[dict[str, Any]] = []
        sponsor_people_ids: set[int] = set()
        roll_call_ids: set[int] = set()
        fetched = 0

        for entry in changed_bills:
            if fetched >= MAX_BILL_DETAIL_PER_POLL:
                break
            bill_id = entry.get("bill_id")
            if not bill_id:
                continue

            try:
                await asyncio.sleep(INTER_REQUEST_DELAY)
                payload = await self._api_call(client, "getBill", id=bill_id)

                if payload.get("status") not in (None, "OK", "SUCCESS"):
                    logger.warning(
                        "LegiScan getBill(%s) status: %s",
                        bill_id,
                        payload.get("status"),
                    )
                    continue

                bill_data = payload.get("bill", {})
                if not bill_data:
                    continue

                details.append(bill_data)

                state = bill_data.get("state", entry.get("state", ""))
                jid = jurisdiction_map.get(state.upper()) if state else None
                if jid:
                    await self._upsert_full_bill(bill_data, jid)

                for sponsor in bill_data.get("sponsors", []):
                    pid = sponsor.get("people_id")
                    if pid:
                        sponsor_people_ids.add(int(pid))

                for vote in bill_data.get("votes", []):
                    rcid = vote.get("roll_call_id")
                    if rcid:
                        roll_call_ids.add(int(rcid))

                fetched += 1

            except Exception:
                logger.exception("Error fetching bill detail bill_id=%s", bill_id)

        return details, sponsor_people_ids, roll_call_ids

    async def _upsert_full_bill(
        self,
        bill_data: dict[str, Any],
        jurisdiction_id: int,
    ) -> None:
        """Upsert a fully-detailed bill, its actions, and sponsor links."""
        bill_id = bill_data.get("bill_id")
        source_id = f"legiscan:{bill_id}"
        bill_number = bill_data.get("bill_number", "")
        title = bill_data.get("title", "")
        description = bill_data.get("description", "")
        status = _status_text(bill_data.get("status"))
        chamber = _chamber_text(
            bill_data.get("body", bill_data.get("chamber")),
        )
        session_info = bill_data.get("session", {})
        session_name = (
            session_info.get("session_name", "")
            if isinstance(session_info, dict)
            else str(session_info)
        )

        texts = bill_data.get("texts", [])
        full_text_url = None
        if texts and isinstance(texts, list):
            latest_text = texts[-1] if texts else {}
            full_text_url = latest_text.get("state_link") or latest_text.get("url")

        subjects = bill_data.get("subjects", [])
        subjects_str = None
        if subjects and isinstance(subjects, list):
            subject_names = [
                s.get("subject_name", "") for s in subjects if isinstance(s, dict)
            ]
            subjects_str = "; ".join(filter(None, subject_names)) or None

        history = bill_data.get("history", [])
        introduced_date = None
        last_action_date = None
        if history and isinstance(history, list):
            sorted_history = sorted(
                history,
                key=lambda h: h.get("date", "0000-00-00"),
            )
            introduced_date = _parse_date(sorted_history[0].get("date"))
            last_action_date = _parse_date(sorted_history[-1].get("date"))

        async with async_session() as db:
            stmt = pg_insert(Bill).values(
                jurisdiction_id=jurisdiction_id,
                source_id=source_id,
                bill_number=bill_number,
                title=title or bill_number,
                summary=description or None,
                status=status,
                introduced_date=introduced_date,
                last_action_date=last_action_date,
                chamber=chamber,
                session=session_name,
                subjects=subjects_str,
                full_text_url=full_text_url,
            ).on_conflict_do_update(
                index_elements=[Bill.source_id],
                set_={
                    "title": title or bill_number,
                    "summary": description or None,
                    "status": status,
                    "introduced_date": introduced_date,
                    "last_action_date": last_action_date,
                    "chamber": chamber,
                    "session": session_name,
                    "subjects": subjects_str,
                    "full_text_url": full_text_url,
                },
            )
            await db.execute(stmt)
            await db.flush()

            db_bill_id = (await db.execute(
                select(Bill.id).where(Bill.source_id == source_id),
            )).scalar_one()

            if history and isinstance(history, list):
                for action in history:
                    action_date = _parse_date(action.get("date"))
                    action_desc = action.get("action", "")
                    action_chamber = _chamber_text(action.get("chamber"))

                    existing = (await db.execute(
                        select(BillAction.id).where(
                            BillAction.bill_id == db_bill_id,
                            BillAction.description == action_desc,
                            BillAction.action_date == action_date,
                        ),
                    )).scalar_one_or_none()

                    if not existing:
                        action_type = action.get("type")
                        db.add(BillAction(
                            bill_id=db_bill_id,
                            action_date=action_date,
                            action_type=str(action_type) if action_type else None,
                            description=action_desc,
                            chamber=action_chamber,
                        ))

            sponsors = bill_data.get("sponsors", [])
            if sponsors and isinstance(sponsors, list):
                for sponsor in sponsors:
                    people_id = sponsor.get("people_id")
                    if not people_id:
                        continue
                    person_source_id = f"legiscan:person:{people_id}"

                    official_id = (await db.execute(
                        select(Official.id).where(
                            Official.source_id == person_source_id,
                        ),
                    )).scalar_one_or_none()

                    if not official_id:
                        continue

                    sponsor_type = sponsor.get("sponsor_type") or sponsor.get("type")
                    existing_sponsor = (await db.execute(
                        select(BillSponsor.id).where(
                            BillSponsor.bill_id == db_bill_id,
                            BillSponsor.official_id == official_id,
                        ),
                    )).scalar_one_or_none()

                    if not existing_sponsor:
                        db.add(BillSponsor(
                            bill_id=db_bill_id,
                            official_id=official_id,
                            sponsor_type=str(sponsor_type) if sponsor_type else None,
                        ))

            await db.commit()

    # ------------------------------------------------------------------
    # 5. getRollCall — roll call vote data
    # ------------------------------------------------------------------

    async def _fetch_roll_calls(
        self,
        client: httpx.AsyncClient,
        roll_call_ids: set[int],
    ) -> list[dict[str, Any]]:
        """Fetch roll call details for the given IDs, max MAX_ROLLCALL_PER_POLL."""
        results: list[dict[str, Any]] = []
        fetched = 0

        for rc_id in sorted(roll_call_ids):
            if fetched >= MAX_ROLLCALL_PER_POLL:
                break

            try:
                await asyncio.sleep(INTER_REQUEST_DELAY)
                payload = await self._api_call(client, "getRollCall", id=rc_id)

                if payload.get("status") not in (None, "OK", "SUCCESS"):
                    logger.warning(
                        "LegiScan getRollCall(%s) status: %s",
                        rc_id,
                        payload.get("status"),
                    )
                    continue

                roll_call = payload.get("roll_call", {})
                if roll_call:
                    results.append(roll_call)
                    await self._store_roll_call_actions(roll_call)

                fetched += 1

            except Exception:
                logger.exception("Error fetching roll call id=%s", rc_id)

        return results

    async def _store_roll_call_actions(
        self,
        roll_call: dict[str, Any],
    ) -> None:
        """Persist a roll-call vote as a BillAction on the related bill."""
        ls_bill_id = roll_call.get("bill_id")
        if not ls_bill_id:
            return

        source_id = f"legiscan:{ls_bill_id}"
        vote_date = _parse_date(roll_call.get("date"))
        yea = roll_call.get("yea", 0)
        nay = roll_call.get("nay", 0)
        passed = roll_call.get("passed")
        desc = roll_call.get("desc", "Roll Call Vote")
        chamber = _chamber_text(roll_call.get("chamber"))
        outcome = "Passed" if passed else "Failed"
        description = f"{desc} — Yea: {yea}, Nay: {nay} ({outcome})"

        async with async_session() as db:
            db_bill_id = (await db.execute(
                select(Bill.id).where(Bill.source_id == source_id),
            )).scalar_one_or_none()

            if not db_bill_id:
                return

            existing = (await db.execute(
                select(BillAction.id).where(
                    BillAction.bill_id == db_bill_id,
                    BillAction.description == description,
                    BillAction.action_date == vote_date,
                ),
            )).scalar_one_or_none()

            if not existing:
                db.add(BillAction(
                    bill_id=db_bill_id,
                    action_date=vote_date,
                    action_type="vote",
                    description=description,
                    chamber=chamber,
                ))
                await db.commit()

    # ------------------------------------------------------------------
    # 6. getPerson — legislator biographical data
    # ------------------------------------------------------------------

    async def _fetch_people(
        self,
        client: httpx.AsyncClient,
        people_ids: set[int],
        jurisdiction_map: dict[str, int],
    ) -> list[dict[str, Any]]:
        """Fetch legislator records for the given people IDs."""
        results: list[dict[str, Any]] = []
        fetched = 0

        for pid in sorted(people_ids):
            if fetched >= MAX_PERSON_PER_POLL:
                break

            try:
                await asyncio.sleep(INTER_REQUEST_DELAY)
                payload = await self._api_call(client, "getPerson", id=pid)

                if payload.get("status") not in (None, "OK", "SUCCESS"):
                    logger.warning(
                        "LegiScan getPerson(%s) status: %s",
                        pid,
                        payload.get("status"),
                    )
                    continue

                person = payload.get("person", {})
                if person:
                    results.append(person)
                    await self._upsert_person(person, jurisdiction_map)

                fetched += 1

            except Exception:
                logger.exception("Error fetching person id=%s", pid)

        return results

    async def _upsert_person(
        self,
        person: dict[str, Any],
        jurisdiction_map: dict[str, int],
    ) -> None:
        """Upsert a legislator into the Official table."""
        people_id = person.get("people_id") or person.get("person_id")
        if not people_id:
            return

        state = person.get("state", "")
        jid = jurisdiction_map.get(state.upper()) if state else None
        if not jid:
            jid = jurisdiction_map.get("US")
        if not jid:
            logger.warning(
                "No jurisdiction found for person %s state=%s", people_id, state,
            )
            return

        source_id = f"legiscan:person:{people_id}"
        first_name = person.get("first_name", "")
        last_name = person.get("last_name", "")
        name = person.get("name") or f"{first_name} {last_name}".strip()
        party = person.get("party", None)
        role = person.get("role", None)
        district = person.get("district", None)
        chamber = _chamber_text(person.get("role"))

        party_map: dict[str, str] = {"D": "Democrat", "R": "Republican", "I": "Independent", "L": "Libertarian", "G": "Green"}
        party_full = party_map.get(party, party) if party else None

        async with async_session() as db:
            stmt = pg_insert(Official).values(
                jurisdiction_id=jid,
                source_id=source_id,
                name=name,
                title=role,
                party=party_full,
                chamber=chamber,
                district=str(district) if district else None,
            ).on_conflict_do_update(
                index_elements=[Official.source_id],
                set_={
                    "name": name,
                    "title": role,
                    "party": party_full,
                    "chamber": chamber,
                    "district": str(district) if district else None,
                },
            )
            await db.execute(stmt)
            await db.commit()

    # ------------------------------------------------------------------
    # 7. getSearchRaw — keyword search
    # ------------------------------------------------------------------

    async def _search_bills(
        self,
        client: httpx.AsyncClient,
        query: str,
        state: str = "ALL",
    ) -> list[dict[str, Any]]:
        """Search LegiScan for bills matching *query* in *state*."""
        results: list[dict[str, Any]] = []

        try:
            await asyncio.sleep(INTER_REQUEST_DELAY)
            payload = await self._api_call(
                client, "getSearchRaw", state=state, query=query,
            )

            if payload.get("status") not in (None, "OK", "SUCCESS"):
                logger.warning(
                    "LegiScan getSearchRaw(%s, %s) status: %s",
                    state,
                    query,
                    payload.get("status"),
                )
                return results

            searchresult = payload.get("searchresult", {})
            if isinstance(searchresult, dict):
                for key, entry in searchresult.items():
                    if key == "summary":
                        continue
                    if isinstance(entry, dict):
                        results.append(entry)
            elif isinstance(searchresult, list):
                for item in searchresult:
                    if isinstance(item, dict):
                        results.append(item)

        except Exception:
            logger.exception(
                "Error in getSearchRaw query=%r state=%s", query, state,
            )

        return results

    # ------------------------------------------------------------------
    # Main poll orchestrator
    # ------------------------------------------------------------------

    async def poll(self) -> list[dict]:
        if not settings.legiscan_api_key.strip():
            logger.warning("LegiScan API key is empty; skipping poll")
            return []

        jurisdiction_map = await self._build_jurisdiction_map()
        if not jurisdiction_map:
            logger.warning("No jurisdictions in database; skipping LegiScan poll")
            return []

        out: list[dict[str, Any]] = []

        async with httpx.AsyncClient(timeout=120.0) as client:

            # --- 1. Monitor list (change detection) ---
            monitor_entries = await self._safe_call(
                self._fetch_monitor_list, client,
            )
            out.extend(
                {"source": "monitor", **e} for e in monitor_entries
            )

            monitor_states: set[str] = {
                e["state"].upper()
                for e in monitor_entries
                if e.get("state")
            }

            # --- 2. Rotating state master list pull ---
            # Always pull bills for a rotating slice of states,
            # regardless of whether the monitor list has entries.
            rotation_states = self._next_rotation_states()
            all_target_states = sorted(monitor_states | set(rotation_states))

            sessions = await self._safe_call(
                self._fetch_session_list, client, set(all_target_states),
            )
            out.extend(
                {"source": "session", **s} for s in sessions
            )

            # --- 3. Master list for target states ---
            master_bills = await self._safe_call(
                self._fetch_master_lists,
                client,
                all_target_states,
                jurisdiction_map,
            )
            out.extend(
                {"source": "masterlist", **b} for b in master_bills
            )

            # --- 4. Bill details for changed bills ---
            bill_details, sponsor_ids, rc_ids = [], set(), set()
            if monitor_entries:
                result = await self._safe_call(
                    self._fetch_bill_details,
                    client,
                    monitor_entries,
                    jurisdiction_map,
                )
                if result:
                    bill_details, sponsor_ids, rc_ids = result
                    out.extend(
                        {"source": "bill_detail", "bill_id": b.get("bill_id")}
                        for b in bill_details
                    )

            # --- 5. People (sponsors of changed bills) ---
            if sponsor_ids:
                people = await self._safe_call(
                    self._fetch_people, client, sponsor_ids, jurisdiction_map,
                )
                out.extend(
                    {"source": "person", "people_id": p.get("people_id")}
                    for p in people
                )

            # --- 6. Roll calls for changed bills ---
            if rc_ids:
                roll_calls = await self._safe_call(
                    self._fetch_roll_calls, client, rc_ids,
                )
                out.extend(
                    {"source": "roll_call", "roll_call_id": rc.get("roll_call_id")}
                    for rc in roll_calls
                )

        logger.info("LegiScan poll complete — %d total records", len(out))
        return out

    @staticmethod
    def _next_rotation_states() -> list[str]:
        """Return the next 5 states in rotation to pull master lists for."""
        global _poll_rotation_index
        start = _poll_rotation_index % len(ALL_STATE_ABBRS)
        end = start + MAX_MASTERLIST_STATES_PER_POLL
        states = ALL_STATE_ABBRS[start:end]
        if end > len(ALL_STATE_ABBRS):
            states += ALL_STATE_ABBRS[: end - len(ALL_STATE_ABBRS)]
        _poll_rotation_index = end % len(ALL_STATE_ABBRS)
        return states

    # ------------------------------------------------------------------
    # Safe wrapper for grouped calls
    # ------------------------------------------------------------------

    @staticmethod
    async def _safe_call(coro_func, *args, **kwargs):
        """Call an async helper, catching and logging any exception."""
        try:
            return await coro_func(*args, **kwargs)
        except Exception:
            logger.exception("LegiScan worker error in %s", coro_func.__name__)
            return [] if "fetch" in coro_func.__name__ else None
