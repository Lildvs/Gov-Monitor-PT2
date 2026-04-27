"""State government data worker -- pulls EOs, regulatory actions, judicial decisions,
press events, and guidance from state government RSS feeds and public APIs."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
from datetime import datetime
from typing import Any

import feedparser
import httpx
from sqlalchemy import select

from app.database import async_session
from app.dateutils import parse_rss_event_date, parse_us_human_date
from app.models.executive_order import ExecutiveOrder
from app.models.guidance_document import GuidanceDocument
from app.models.interview import Interview
from app.models.judicial_decision import JudicialDecision
from app.models.jurisdiction import Jurisdiction
from app.models.press_event import PressEvent
from app.models.regulatory_action import RegulatoryAction
from app.utils import normalize_eo_title, strip_html
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

STATES_PER_POLL = 5
RATE_LIMIT_DELAY = 1.0

_rotation_index = 0

ALL_STATES = [
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
    "DC",
]

STATE_FEEDS: dict[str, dict[str, list[dict[str, str]]]] = {
    "AL": {
        "eo": [{"url": "https://governor.alabama.gov/feed/", "name": "AL Governor"}],
        "press": [{"url": "https://governor.alabama.gov/feed/", "name": "AL Governor Press"}],
        "judicial": [{"url": "https://www.alabamaadministrativecode.state.al.us/rss.aspx", "name": "AL Admin Code"}],
    },
    "AK": {
        "eo": [{"url": "https://gov.alaska.gov/feed/", "name": "AK Governor"}],
        "press": [{"url": "https://gov.alaska.gov/feed/", "name": "AK Governor Press"}],
    },
    "AZ": {
        "eo": [{"url": "https://azgovernor.gov/feed", "name": "AZ Governor"}],
        "press": [{"url": "https://azgovernor.gov/feed", "name": "AZ Governor Press"}],
        "regulatory": [{"url": "https://apps.azsos.gov/public_services/register/rss.cfm", "name": "AZ Regulatory"}],
    },
    "AR": {
        "eo": [{"url": "https://governor.arkansas.gov/feed/", "name": "AR Governor"}],
        "press": [{"url": "https://governor.arkansas.gov/feed/", "name": "AR Governor Press"}],
    },
    "CA": {
        "eo": [{"url": "https://www.gov.ca.gov/feed/", "name": "CA Governor"}],
        "press": [{"url": "https://www.gov.ca.gov/feed/", "name": "CA Governor Press"}],
        "judicial": [{"url": "https://www.courts.ca.gov/cms/rss/feed1.xml", "name": "CA Courts"}],
        "regulatory": [{"url": "https://www.oal.ca.gov/rss/", "name": "CA OAL"}],
    },
    "CO": {
        "eo": [{"url": "https://www.colorado.gov/governor/rss.xml", "name": "CO Governor"}],
        "press": [{"url": "https://www.colorado.gov/governor/rss.xml", "name": "CO Governor Press"}],
    },
    "CT": {
        "eo": [{"url": "https://portal.ct.gov/governor/news/rss", "name": "CT Governor"}],
        "press": [{"url": "https://portal.ct.gov/governor/news/rss", "name": "CT Governor Press"}],
    },
    "DE": {
        "press": [{"url": "https://news.delaware.gov/feed/", "name": "DE News"}],
    },
    "FL": {
        "eo": [{"url": "https://www.flgov.com/feed/", "name": "FL Governor"}],
        "press": [{"url": "https://www.flgov.com/feed/", "name": "FL Governor Press"}],
        "judicial": [{"url": "https://www.floridasupremecourt.org/Opinions/RSS", "name": "FL Supreme Court"}],
    },
    "GA": {
        "eo": [{"url": "https://gov.georgia.gov/feed", "name": "GA Governor"}],
        "press": [{"url": "https://gov.georgia.gov/feed", "name": "GA Governor Press"}],
    },
    "HI": {
        "eo": [{"url": "https://governor.hawaii.gov/feed/", "name": "HI Governor"}],
        "press": [{"url": "https://governor.hawaii.gov/feed/", "name": "HI Governor Press"}],
    },
    "ID": {
        "eo": [{"url": "https://gov.idaho.gov/feed/", "name": "ID Governor"}],
        "press": [{"url": "https://gov.idaho.gov/feed/", "name": "ID Governor Press"}],
    },
    "IL": {
        "eo": [{"url": "https://www.illinois.gov/news/press-releases.rss", "name": "IL Governor"}],
        "press": [{"url": "https://www.illinois.gov/news/press-releases.rss", "name": "IL Press"}],
    },
    "IN": {
        "eo": [{"url": "https://www.in.gov/gov/rss/", "name": "IN Governor"}],
        "press": [{"url": "https://www.in.gov/gov/rss/", "name": "IN Governor Press"}],
    },
    "IA": {
        "eo": [{"url": "https://governor.iowa.gov/feed/", "name": "IA Governor"}],
        "press": [{"url": "https://governor.iowa.gov/feed/", "name": "IA Governor Press"}],
    },
    "KS": {
        "eo": [{"url": "https://governor.kansas.gov/feed/", "name": "KS Governor"}],
        "press": [{"url": "https://governor.kansas.gov/feed/", "name": "KS Governor Press"}],
    },
    "KY": {
        "eo": [{"url": "https://governor.ky.gov/feed", "name": "KY Governor"}],
        "press": [{"url": "https://governor.ky.gov/feed", "name": "KY Governor Press"}],
    },
    "LA": {
        "eo": [{"url": "https://gov.louisiana.gov/feed/", "name": "LA Governor"}],
        "press": [{"url": "https://gov.louisiana.gov/feed/", "name": "LA Governor Press"}],
    },
    "ME": {
        "eo": [{"url": "https://www.maine.gov/governor/feed/", "name": "ME Governor"}],
        "press": [{"url": "https://www.maine.gov/governor/feed/", "name": "ME Governor Press"}],
    },
    "MD": {
        "eo": [{"url": "https://governor.maryland.gov/feed/", "name": "MD Governor"}],
        "press": [{"url": "https://governor.maryland.gov/feed/", "name": "MD Governor Press"}],
    },
    "MA": {
        "eo": [{"url": "https://www.mass.gov/news/rss", "name": "MA Governor"}],
        "press": [{"url": "https://www.mass.gov/news/rss", "name": "MA Press"}],
        "judicial": [{"url": "https://www.mass.gov/courts/rss", "name": "MA Courts"}],
    },
    "MI": {
        "eo": [{"url": "https://www.michigan.gov/whitmer/news/rss", "name": "MI Governor"}],
        "press": [{"url": "https://www.michigan.gov/whitmer/news/rss", "name": "MI Governor Press"}],
    },
    "MN": {
        "eo": [{"url": "https://mn.gov/governor/newsroom/rss/", "name": "MN Governor"}],
        "press": [{"url": "https://mn.gov/governor/newsroom/rss/", "name": "MN Governor Press"}],
    },
    "MS": {
        "eo": [{"url": "https://www.governorbryant.ms.gov/feed/", "name": "MS Governor"}],
        "press": [{"url": "https://www.governorbryant.ms.gov/feed/", "name": "MS Governor Press"}],
    },
    "MO": {
        "eo": [{"url": "https://governor.mo.gov/feed/", "name": "MO Governor"}],
        "press": [{"url": "https://governor.mo.gov/feed/", "name": "MO Governor Press"}],
    },
    "MT": {
        "eo": [{"url": "https://governor.mt.gov/feed/", "name": "MT Governor"}],
        "press": [{"url": "https://governor.mt.gov/feed/", "name": "MT Governor Press"}],
    },
    "NE": {
        "eo": [{"url": "https://governor.nebraska.gov/feed/", "name": "NE Governor"}],
        "press": [{"url": "https://governor.nebraska.gov/feed/", "name": "NE Governor Press"}],
    },
    "NV": {
        "eo": [{"url": "https://gov.nv.gov/feed/", "name": "NV Governor"}],
        "press": [{"url": "https://gov.nv.gov/feed/", "name": "NV Governor Press"}],
    },
    "NH": {
        "eo": [{"url": "https://www.governor.nh.gov/feed/", "name": "NH Governor"}],
        "press": [{"url": "https://www.governor.nh.gov/feed/", "name": "NH Governor Press"}],
    },
    "NJ": {
        "eo": [{"url": "https://www.nj.gov/governor/news/rss/", "name": "NJ Governor"}],
        "press": [{"url": "https://www.nj.gov/governor/news/rss/", "name": "NJ Governor Press"}],
    },
    "NM": {
        "eo": [{"url": "https://www.governor.state.nm.us/feed/", "name": "NM Governor"}],
        "press": [{"url": "https://www.governor.state.nm.us/feed/", "name": "NM Governor Press"}],
    },
    "NY": {
        "eo": [{"url": "https://www.governor.ny.gov/rss.xml", "name": "NY Governor"}],
        "press": [{"url": "https://www.governor.ny.gov/rss.xml", "name": "NY Governor Press"}],
        "judicial": [{"url": "https://www.nycourts.gov/ctapps/rss.html", "name": "NY Courts"}],
    },
    "NC": {
        "eo": [{"url": "https://governor.nc.gov/feed/", "name": "NC Governor"}],
        "press": [{"url": "https://governor.nc.gov/feed/", "name": "NC Governor Press"}],
    },
    "ND": {
        "eo": [{"url": "https://www.governor.nd.gov/feed/", "name": "ND Governor"}],
        "press": [{"url": "https://www.governor.nd.gov/feed/", "name": "ND Governor Press"}],
    },
    "OH": {
        "eo": [{"url": "https://governor.ohio.gov/feed/", "name": "OH Governor"}],
        "press": [{"url": "https://governor.ohio.gov/feed/", "name": "OH Governor Press"}],
    },
    "OK": {
        "eo": [{"url": "https://www.governor.ok.gov/feed/", "name": "OK Governor"}],
        "press": [{"url": "https://www.governor.ok.gov/feed/", "name": "OK Governor Press"}],
    },
    "OR": {
        "eo": [{"url": "https://www.oregon.gov/gov/Pages/rss.aspx", "name": "OR Governor"}],
        "press": [{"url": "https://www.oregon.gov/gov/Pages/rss.aspx", "name": "OR Governor Press"}],
    },
    "PA": {
        "eo": [{"url": "https://www.governor.pa.gov/feed/", "name": "PA Governor"}],
        "press": [{"url": "https://www.governor.pa.gov/feed/", "name": "PA Governor Press"}],
    },
    "RI": {
        "eo": [{"url": "https://governor.ri.gov/feed/", "name": "RI Governor"}],
        "press": [{"url": "https://governor.ri.gov/feed/", "name": "RI Governor Press"}],
    },
    "SC": {
        "eo": [{"url": "https://governor.sc.gov/feed/", "name": "SC Governor"}],
        "press": [{"url": "https://governor.sc.gov/feed/", "name": "SC Governor Press"}],
    },
    "SD": {
        "eo": [{"url": "https://governor.sd.gov/feed/", "name": "SD Governor"}],
        "press": [{"url": "https://governor.sd.gov/feed/", "name": "SD Governor Press"}],
    },
    "TN": {
        "eo": [{"url": "https://www.tn.gov/governor/news.rss", "name": "TN Governor"}],
        "press": [{"url": "https://www.tn.gov/governor/news.rss", "name": "TN Governor Press"}],
    },
    "TX": {
        "eo": [{"url": "https://gov.texas.gov/news/rss", "name": "TX Governor"}],
        "press": [{"url": "https://gov.texas.gov/news/rss", "name": "TX Governor Press"}],
    },
    "UT": {
        "eo": [{"url": "https://governor.utah.gov/feed/", "name": "UT Governor"}],
        "press": [{"url": "https://governor.utah.gov/feed/", "name": "UT Governor Press"}],
    },
    "VT": {
        "eo": [{"url": "https://governor.vermont.gov/feed/", "name": "VT Governor"}],
        "press": [{"url": "https://governor.vermont.gov/feed/", "name": "VT Governor Press"}],
    },
    "VA": {
        "eo": [{"url": "https://www.governor.virginia.gov/newsroom/rss/", "name": "VA Governor"}],
        "press": [{"url": "https://www.governor.virginia.gov/newsroom/rss/", "name": "VA Governor Press"}],
    },
    "WA": {
        "eo": [{"url": "https://governor.wa.gov/feed/", "name": "WA Governor"}],
        "press": [{"url": "https://governor.wa.gov/feed/", "name": "WA Governor Press"}],
        "judicial": [{"url": "https://www.courts.wa.gov/rss/?fa=rss.rss&type=opinions", "name": "WA Courts"}],
    },
    "WV": {
        "eo": [{"url": "https://governor.wv.gov/feed/", "name": "WV Governor"}],
        "press": [{"url": "https://governor.wv.gov/feed/", "name": "WV Governor Press"}],
    },
    "WI": {
        "eo": [{"url": "https://evers.wi.gov/feed/", "name": "WI Governor"}],
        "press": [{"url": "https://evers.wi.gov/feed/", "name": "WI Governor Press"}],
    },
    "WY": {
        "eo": [{"url": "https://governor.wyo.gov/feed/", "name": "WY Governor"}],
        "press": [{"url": "https://governor.wyo.gov/feed/", "name": "WY Governor Press"}],
    },
    "DC": {
        "eo": [{"url": "https://mayor.dc.gov/newsroom/rss.xml", "name": "DC Mayor"}],
        "press": [{"url": "https://mayor.dc.gov/newsroom/rss.xml", "name": "DC Mayor Press"}],
    },
}


def _entry_id(feed_url: str, link: str, title: str) -> str:
    raw = f"{feed_url}|{link}|{title}"
    return hashlib.sha1(raw.encode()).hexdigest()


_MONTHS_ALT = (
    "January|February|March|April|May|June|July|August|"
    "September|October|November|December"
)
_DATE_PHRASE = (
    rf"\b(?:{_MONTHS_ALT})\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b"
)


def _build_action_re(verbs: tuple[str, ...]) -> re.Pattern[str]:
    """Build a regex matching ``<verb> ... <Month D, YYYY>`` within ~80 chars."""
    verb_alt = "|".join(verbs)
    return re.compile(
        rf"\b(?:{verb_alt})\b[^.\n]{{0,80}}?({_DATE_PHRASE})",
        re.IGNORECASE,
    )


_EO_ACTION_RE = _build_action_re(
    ("sign\\w*", "issu\\w*", "executed", "ordered", "proclaim\\w*"),
)
_JUDICIAL_ACTION_RE = _build_action_re(
    ("decid\\w*", "rul\\w*", "issu\\w*", "filed", "handed down"),
)
_GUIDANCE_ACTION_RE = _build_action_re(
    ("effective", "takes effect", "took effect", "in effect on", "becomes effective"),
)


def _extract_action_date(
    title: str,
    summary: str | None,
    pattern: re.Pattern[str],
) -> datetime | None:
    """Find a verb-anchored date in title or summary; return parsed noon UTC."""
    for text in (title, summary):
        if not text:
            continue
        m = pattern.search(text)
        if m:
            parsed = parse_us_human_date(m.group(1))
            if parsed:
                return parsed
    return None


def _classify_entry(title: str, summary: str | None) -> str:
    """Heuristic classification of a governor feed entry."""
    text = (title + " " + (summary or "")).lower()
    eo_keywords = [
        "executive order", "executive directive", "proclamation",
        "emergency declaration", "state of emergency",
    ]
    reg_keywords = [
        "regulation", "rule", "rulemaking", "administrative code",
        "compliance", "enforcement action", "regulatory",
    ]
    judicial_keywords = [
        "court", "opinion", "ruling", "decision", "judge", "justice",
        "verdict", "sentence", "appeal",
    ]
    guidance_keywords = [
        "guidance", "advisory", "bulletin", "memorandum", "directive",
        "policy update", "instruction",
    ]
    for kw in eo_keywords:
        if kw in text:
            return "eo"
    for kw in reg_keywords:
        if kw in text:
            return "regulatory"
    for kw in judicial_keywords:
        if kw in text:
            return "judicial"
    for kw in guidance_keywords:
        if kw in text:
            return "guidance"
    return "press"


class StateGovWorker(BaseWorker):
    """Pulls state-level government data from governor office RSS feeds."""

    def get_source_name(self) -> str:
        return "state_gov"

    async def get_schedule(self) -> str:
        return "interval_minutes=120"

    @property
    def rotation_cycles(self) -> int:
        return math.ceil(len(ALL_STATES) / STATES_PER_POLL)

    async def poll(self) -> list[dict]:
        states = self._next_rotation_states()
        return await self._poll_states(states)

    async def _poll_states(self, states: list[str]) -> list[dict]:
        jurisdiction_map = await self._build_jurisdiction_map()
        if not jurisdiction_map:
            logger.warning("No jurisdictions found; skipping state gov poll")
            return []

        logger.info("StateGovWorker polling %d states: %s", len(states), states)

        results: list[dict] = []

        async with httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            headers={"User-Agent": "GovDashboard/1.0"},
        ) as client:
            for state_abbr in states:
                feeds = STATE_FEEDS.get(state_abbr, {})
                if not feeds:
                    continue

                jid = jurisdiction_map.get(state_abbr)
                if not jid:
                    continue

                all_feed_urls: list[tuple[str, str, str]] = []
                for feed_type, feed_list in feeds.items():
                    for feed_def in feed_list:
                        all_feed_urls.append(
                            (feed_def["url"], feed_def["name"], feed_type),
                        )

                for feed_url, feed_name, feed_type in all_feed_urls:
                    try:
                        await asyncio.sleep(RATE_LIMIT_DELAY)
                        resp = await client.get(feed_url)
                        if resp.status_code != 200:
                            continue
                        feed = feedparser.parse(resp.text)
                        entries = feed.get("entries", [])

                        persisted = await self._persist_entries(
                            entries, jid, state_abbr, feed_url, feed_name, feed_type,
                        )
                        results.extend(persisted)

                    except Exception:
                        logger.debug(
                            "Error fetching feed %s for %s", feed_url, state_abbr,
                        )

        logger.info("StateGovWorker poll complete — %d records from %d states", len(results), len(states))
        return results

    async def _persist_entries(
        self,
        entries: list[dict],
        jurisdiction_id: int,
        state_abbr: str,
        feed_url: str,
        feed_name: str,
        feed_type: str,
    ) -> list[dict]:
        results: list[dict] = []

        async with async_session() as db:
            for entry in entries[:25]:
                title = entry.get("title", "").strip()
                if not title:
                    continue

                link = entry.get("link", "")
                raw_summary = entry.get("summary", "") or entry.get("description", "")
                if not raw_summary:
                    content_list = entry.get("content")
                    if isinstance(content_list, list) and content_list:
                        raw_summary = content_list[0].get("value", "")
                summary = strip_html(raw_summary, 2000) if raw_summary else ""
                published = parse_rss_event_date(entry)
                sid = _entry_id(feed_url, link, title)

                if feed_type == "press":
                    classification = _classify_entry(title, summary)
                else:
                    classification = feed_type

                try:
                    if classification == "eo":
                        clean_title, order_number = normalize_eo_title(title, link)
                        source_id = f"state_gov:eo:{sid}"
                        existing = await db.execute(
                            select(ExecutiveOrder.id)
                            .where(ExecutiveOrder.source_id == source_id)
                            .limit(1),
                        )
                        if existing.scalar_one_or_none() is not None:
                            continue
                        signing_dt = _extract_action_date(title, summary, _EO_ACTION_RE) or published
                        db.add(ExecutiveOrder(
                            jurisdiction_id=jurisdiction_id,
                            source_id=source_id,
                            order_number=order_number,
                            title=clean_title[:2000],
                            summary=summary[:2000] if summary else None,
                            signing_date=signing_dt,
                            publication_date=published,
                            status="signed",
                            full_text_url=link or None,
                        ))
                        results.append({"type": "eo", "state": state_abbr, "title": clean_title[:80]})

                    elif classification == "regulatory":
                        source_id = f"state_gov:reg:{sid}"
                        existing = await db.execute(
                            select(RegulatoryAction.id)
                            .where(RegulatoryAction.source_id == source_id)
                            .limit(1),
                        )
                        if existing.scalar_one_or_none() is not None:
                            continue
                        db.add(RegulatoryAction(
                            jurisdiction_id=jurisdiction_id,
                            source_id=source_id,
                            agency=feed_name,
                            title=title[:2000],
                            summary=summary[:2000] if summary else None,
                            action_type="state_regulatory",
                            source_url=link or None,
                            status="proposed",
                        ))
                        results.append({"type": "regulatory", "state": state_abbr, "title": title[:80]})

                    elif classification == "judicial":
                        source_id = f"state_gov:jud:{sid}"
                        existing = await db.execute(
                            select(JudicialDecision.id)
                            .where(JudicialDecision.source_id == source_id)
                            .limit(1),
                        )
                        if existing.scalar_one_or_none() is not None:
                            continue
                        decision_dt = _extract_action_date(title, summary, _JUDICIAL_ACTION_RE) or published
                        db.add(JudicialDecision(
                            jurisdiction_id=jurisdiction_id,
                            source_id=source_id,
                            court=f"{state_abbr} State Court",
                            title=title[:2000],
                            summary=summary[:2000] if summary else None,
                            decision_date=decision_dt,
                            opinion_url=link or None,
                        ))
                        results.append({"type": "judicial", "state": state_abbr, "title": title[:80]})

                    elif classification == "guidance":
                        source_id = f"state_gov:guid:{sid}"
                        existing = await db.execute(
                            select(GuidanceDocument.id)
                            .where(GuidanceDocument.source_id == source_id)
                            .limit(1),
                        )
                        if existing.scalar_one_or_none() is not None:
                            continue
                        effective_dt = _extract_action_date(title, summary, _GUIDANCE_ACTION_RE) or published
                        db.add(GuidanceDocument(
                            jurisdiction_id=jurisdiction_id,
                            source_id=source_id,
                            agency=feed_name,
                            title=title[:2000],
                            summary=summary[:2000] if summary else None,
                            effective_date=effective_dt,
                            source_url=link or None,
                            status="active",
                        ))
                        results.append({"type": "guidance", "state": state_abbr, "title": title[:80]})

                    else:
                        source_id = f"state_gov:press:{sid}"
                        existing = await db.execute(
                            select(PressEvent.id)
                            .where(PressEvent.source_id == source_id)
                            .limit(1),
                        )
                        if existing.scalar_one_or_none() is not None:
                            continue
                        db.add(PressEvent(
                            jurisdiction_id=jurisdiction_id,
                            source_id=source_id,
                            source=feed_name,
                            event_type="state_press",
                            title=title[:2000],
                            summary=summary[:2000] if summary else None,
                            published_at=published,
                            url=link or None,
                        ))
                        results.append({"type": "press", "state": state_abbr, "title": title[:80]})

                except Exception:
                    logger.debug("Error persisting entry %s for %s", title[:40], state_abbr)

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
        global _rotation_index
        start = _rotation_index % len(ALL_STATES)
        end = start + STATES_PER_POLL
        states = ALL_STATES[start:end]
        if end > len(ALL_STATES):
            states += ALL_STATES[: end - len(ALL_STATES)]
        _rotation_index = end % len(ALL_STATES)
        return states
