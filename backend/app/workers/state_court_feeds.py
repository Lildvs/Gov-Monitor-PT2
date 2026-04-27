"""State court opinion feeds worker.

Polls CourtListener Atom feeds for Supreme Court and Appellate Court
opinions across all 50 states + DC.  Supplements Mississippi and Missouri
with third-party RSS feeds where CourtListener coverage is stale.

Feeds are polled in rotation to spread load: each cycle processes a batch
of states, cycling through the full list over multiple poll intervals.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
from datetime import datetime
from xml.etree import ElementTree as ET

import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.judicial_decision import JudicialDecision
from app.models.jurisdiction import Jurisdiction
from app.utils import strip_html
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)

STATES_PER_POLL = 6
FEED_DELAY = 0.8
ATOM_NS = "http://www.w3.org/2005/Atom"
CL_FEED_BASE = "https://www.courtlistener.com/feed/court"

_rotation_index = 0

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

STATE_COURT_SLUGS: dict[str, list[tuple[str, str]]] = {
    "AL": [("ala", "Supreme Court of Alabama"),
           ("alacivapp", "Court of Civil Appeals of Alabama"),
           ("alacrimapp", "Court of Criminal Appeals of Alabama")],
    "AK": [("alaska", "Alaska Supreme Court"),
           ("alaskactapp", "Court of Appeals of Alaska")],
    "AZ": [("ariz", "Arizona Supreme Court"),
           ("arizctapp", "Court of Appeals of Arizona")],
    "AR": [("ark", "Supreme Court of Arkansas"),
           ("arkctapp", "Court of Appeals of Arkansas")],
    "CA": [("cal", "California Supreme Court"),
           ("calctapp", "California Court of Appeal")],
    "CO": [("colo", "Supreme Court of Colorado"),
           ("coloctapp", "Colorado Court of Appeals")],
    "CT": [("conn", "Supreme Court of Connecticut"),
           ("connappct", "Connecticut Appellate Court")],
    "DE": [("del", "Supreme Court of Delaware"),
           ("delch", "Court of Chancery of Delaware")],
    "DC": [("dc", "District of Columbia Court of Appeals")],
    "FL": [("fla", "Supreme Court of Florida"),
           ("fladistctapp", "District Court of Appeal of Florida")],
    "GA": [("ga", "Supreme Court of Georgia"),
           ("gactapp", "Court of Appeals of Georgia")],
    "HI": [("haw", "Hawaii Supreme Court"),
           ("hawapp", "Hawaii Intermediate Court of Appeals")],
    "ID": [("idaho", "Idaho Supreme Court"),
           ("idahoctapp", "Idaho Court of Appeals")],
    "IL": [("ill", "Illinois Supreme Court"),
           ("illappct", "Appellate Court of Illinois")],
    "IN": [("ind", "Indiana Supreme Court"),
           ("indctapp", "Indiana Court of Appeals")],
    "IA": [("iowa", "Supreme Court of Iowa"),
           ("iowactapp", "Court of Appeals of Iowa")],
    "KS": [("kan", "Supreme Court of Kansas"),
           ("kanctapp", "Court of Appeals of Kansas")],
    "KY": [("ky", "Kentucky Supreme Court"),
           ("kyctapp", "Court of Appeals of Kentucky")],
    "LA": [("la", "Supreme Court of Louisiana"),
           ("lactapp", "Louisiana Court of Appeal")],
    "ME": [("me", "Supreme Judicial Court of Maine")],
    "MD": [("md", "Court of Appeals of Maryland"),
           ("mdctspecapp", "Court of Special Appeals of Maryland")],
    "MA": [("mass", "Massachusetts Supreme Judicial Court"),
           ("massappct", "Massachusetts Appeals Court")],
    "MI": [("mich", "Michigan Supreme Court"),
           ("michctapp", "Michigan Court of Appeals")],
    "MN": [("minn", "Supreme Court of Minnesota"),
           ("minnctapp", "Court of Appeals of Minnesota")],
    "MS": [("miss", "Mississippi Supreme Court"),
           ("missctapp", "Court of Appeals of Mississippi")],
    "MO": [("mo", "Supreme Court of Missouri"),
           ("moctapp", "Missouri Court of Appeals")],
    "MT": [("mont", "Montana Supreme Court")],
    "NE": [("neb", "Nebraska Supreme Court"),
           ("nebctapp", "Nebraska Court of Appeals")],
    "NV": [("nev", "Nevada Supreme Court"),
           ("nevapp", "Court of Appeals of Nevada")],
    "NH": [("nh", "Supreme Court of New Hampshire")],
    "NJ": [("nj", "Supreme Court of New Jersey"),
           ("njsuperctappdiv", "NJ Superior Court App Division")],
    "NM": [("nm", "New Mexico Supreme Court"),
           ("nmctapp", "New Mexico Court of Appeals")],
    "NY": [("ny", "New York Court of Appeals"),
           ("nyappdiv", "Appellate Division of NY Supreme Court")],
    "NC": [("nc", "Supreme Court of North Carolina"),
           ("ncctapp", "Court of Appeals of North Carolina")],
    "ND": [("nd", "North Dakota Supreme Court"),
           ("ndctapp", "North Dakota Court of Appeals")],
    "OH": [("ohio", "Ohio Supreme Court"),
           ("ohioctapp", "Ohio Court of Appeals")],
    "OK": [("okla", "Supreme Court of Oklahoma"),
           ("oklacivapp", "Court of Civil Appeals of Oklahoma"),
           ("oklacrimapp", "Court of Criminal Appeals of Oklahoma")],
    "OR": [("or", "Oregon Supreme Court"),
           ("orctapp", "Court of Appeals of Oregon")],
    "PA": [("pa", "Supreme Court of Pennsylvania"),
           ("pasuperct", "Superior Court of Pennsylvania")],
    "RI": [("ri", "Supreme Court of Rhode Island")],
    "SC": [("sc", "Supreme Court of South Carolina"),
           ("scctapp", "Court of Appeals of South Carolina")],
    "SD": [("sd", "South Dakota Supreme Court")],
    "TN": [("tenn", "Tennessee Supreme Court"),
           ("tennctapp", "Court of Appeals of Tennessee"),
           ("tenncrimapp", "Court of Criminal Appeals of Tennessee")],
    "TX": [("tex", "Texas Supreme Court"),
           ("texcrimapp", "Court of Criminal Appeals of Texas"),
           ("texapp", "Court of Appeals of Texas")],
    "UT": [("utah", "Utah Supreme Court"),
           ("utahctapp", "Court of Appeals of Utah")],
    "VT": [("vt", "Supreme Court of Vermont")],
    "VA": [("va", "Supreme Court of Virginia"),
           ("vactapp", "Court of Appeals of Virginia")],
    "WA": [("wash", "Washington Supreme Court"),
           ("washctapp", "Court of Appeals of Washington")],
    "WV": [("wva", "West Virginia Supreme Court"),
           ("wvactapp", "Int. Ct. of App. of W.Va.")],
    "WI": [("wis", "Wisconsin Supreme Court"),
           ("wisctapp", "Court of Appeals of Wisconsin")],
    "WY": [("wyo", "Wyoming Supreme Court")],
}

SUPPLEMENTAL_FEEDS: dict[str, list[dict[str, str]]] = {
    "MS": [
        {
            "url": "https://mississippiappeals.com/feed/",
            "name": "Mississippi Appeals Blog",
            "type": "rss",
        },
    ],
    "MO": [
        {
            "url": "https://news.mobar.org/tagfeed/en-us/tags/cases",
            "name": "Missouri Bar Case Summaries",
            "type": "rss",
        },
    ],
}

ALL_STATES = sorted(STATE_COURT_SLUGS.keys())


def _stable_id(slug: str, entry_id: str) -> str:
    raw = f"cl_feed:{slug}|{entry_id}"
    return hashlib.sha1(raw.encode()).hexdigest()


def _supplemental_id(feed_url: str, link: str, title: str) -> str:
    raw = f"state_court_supp:{feed_url}|{link}|{title}"
    return hashlib.sha1(raw.encode()).hexdigest()


def _parse_iso_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val)
        return dt.replace(tzinfo=None)
    except (ValueError, AttributeError, TypeError):
        return None


def _extract_cluster_id(cl_url: str) -> str | None:
    """Pull cluster ID from a CL opinion URL like /opinion/12345/..."""
    m = re.search(r"/opinion/(\d+)/", cl_url)
    return m.group(1) if m else None


def _html_to_plain(html: str) -> str:
    if not html:
        return ""
    text = _TAG_RE.sub(" ", html)
    return _WS_RE.sub(" ", text).strip()


class StateCourtFeedsWorker(BaseWorker):
    """Ingests state court opinions from CourtListener Atom feeds
    and supplemental RSS feeds for Mississippi and Missouri."""

    def get_source_name(self) -> str:
        return "state_court_feeds"

    async def get_schedule(self) -> str:
        return "interval_minutes=30"

    @property
    def rotation_cycles(self) -> int:
        return math.ceil(len(ALL_STATES) / STATES_PER_POLL)

    async def poll(self) -> list[dict]:
        states = self._next_rotation_batch()
        jmap = await self._build_jurisdiction_map()
        if not jmap:
            logger.warning("No jurisdictions found; skipping state court feed poll")
            return []

        logger.info(
            "StateCourtFeedsWorker polling %d states: %s",
            len(states),
            states,
        )

        results: list[dict] = []

        async with httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            headers={"User-Agent": "GovDashboard/1.0"},
        ) as client:
            for state_abbr in states:
                jid = jmap.get(state_abbr)
                if not jid:
                    logger.debug("No jurisdiction for %s", state_abbr)
                    continue

                court_slugs = STATE_COURT_SLUGS.get(state_abbr, [])
                for slug, court_name in court_slugs:
                    feed_url = f"{CL_FEED_BASE}/{slug}/"
                    batch = await self._poll_cl_atom_feed(
                        client, feed_url, slug, court_name, jid, state_abbr,
                    )
                    results.extend(batch)
                    await asyncio.sleep(FEED_DELAY)

                supp_feeds = SUPPLEMENTAL_FEEDS.get(state_abbr, [])
                for feed_def in supp_feeds:
                    batch = await self._poll_supplemental_rss(
                        client, feed_def, jid, state_abbr,
                    )
                    results.extend(batch)
                    await asyncio.sleep(FEED_DELAY)

        logger.info(
            "StateCourtFeedsWorker poll complete: %d records from %d states",
            len(results),
            len(states),
        )
        return results

    async def _poll_cl_atom_feed(
        self,
        client: httpx.AsyncClient,
        feed_url: str,
        slug: str,
        court_name: str,
        jurisdiction_id: int,
        state_abbr: str,
    ) -> list[dict]:
        results: list[dict] = []
        try:
            resp = await client.get(feed_url)
            if resp.status_code != 200:
                logger.debug(
                    "CL feed %s returned HTTP %d", slug, resp.status_code,
                )
                return results

            root = ET.fromstring(resp.text)
            entries = root.findall(f"{{{ATOM_NS}}}entry")

            async with async_session() as db:
                for entry in entries:
                    title = entry.findtext(f"{{{ATOM_NS}}}title", "").strip()
                    if not title:
                        continue

                    entry_id = entry.findtext(f"{{{ATOM_NS}}}id", "")
                    published = entry.findtext(f"{{{ATOM_NS}}}published", "")
                    summary_raw = entry.findtext(f"{{{ATOM_NS}}}summary", "")

                    link_el = entry.find(
                        f"{{{ATOM_NS}}}link[@rel='alternate']",
                    )
                    opinion_url = (
                        link_el.get("href", "") if link_el is not None else ""
                    )

                    pdf_link_el = entry.find(
                        f"{{{ATOM_NS}}}link[@rel='enclosure']",
                    )
                    pdf_url = (
                        pdf_link_el.get("href", "")
                        if pdf_link_el is not None
                        else ""
                    )

                    category_el = entry.find(f"{{{ATOM_NS}}}category")
                    opinion_type = (
                        category_el.get("term", "")
                        if category_el is not None
                        else ""
                    ) or None

                    sid = _stable_id(slug, entry_id or opinion_url or title)
                    source_id = f"cl_feed:{sid}"

                    existing = await db.execute(
                        select(JudicialDecision.id)
                        .where(JudicialDecision.source_id == source_id)
                        .limit(1),
                    )
                    if existing.scalar_one_or_none() is not None:
                        continue

                    summary = _html_to_plain(summary_raw)[:2000] or None

                    jd = JudicialDecision(
                        jurisdiction_id=jurisdiction_id,
                        source_id=source_id,
                        court=court_name,
                        title=title[:2000],
                        summary=summary,
                        decision_date=_parse_iso_dt(published),
                        opinion_type=opinion_type,
                        opinion_url=(opinion_url or pdf_url or None),
                    )
                    db.add(jd)
                    results.append({
                        "type": "judicial",
                        "state": state_abbr,
                        "court": slug,
                        "title": title[:80],
                    })

                if results:
                    await db.commit()

            logger.debug(
                "CL feed %s (%s): %d new decisions",
                slug,
                state_abbr,
                len(results),
            )
        except ET.ParseError:
            logger.debug("CL feed %s: XML parse error", slug)
        except Exception:
            logger.debug("CL feed %s: error polling", slug, exc_info=True)

        return results

    async def _poll_supplemental_rss(
        self,
        client: httpx.AsyncClient,
        feed_def: dict[str, str],
        jurisdiction_id: int,
        state_abbr: str,
    ) -> list[dict]:
        results: list[dict] = []
        feed_url = feed_def["url"]
        feed_name = feed_def["name"]

        try:
            resp = await client.get(feed_url)
            if resp.status_code != 200:
                logger.debug(
                    "Supplemental feed %s returned HTTP %d",
                    feed_name,
                    resp.status_code,
                )
                return results

            root = ET.fromstring(resp.text)
            items = root.findall(".//item")

            async with async_session() as db:
                for item in items[:25]:
                    title = (item.findtext("title") or "").strip()
                    if not title:
                        continue

                    link = (item.findtext("link") or "").strip()
                    pub_date = (item.findtext("pubDate") or "").strip()
                    desc_raw = (
                        item.findtext("description")
                        or item.findtext(
                            "{http://purl.org/rss/1.0/modules/content/}encoded",
                        )
                        or ""
                    )

                    sid = _supplemental_id(feed_url, link, title)
                    source_id = f"state_court_supp:{sid}"

                    existing = await db.execute(
                        select(JudicialDecision.id)
                        .where(JudicialDecision.source_id == source_id)
                        .limit(1),
                    )
                    if existing.scalar_one_or_none() is not None:
                        continue

                    summary = strip_html(desc_raw, 2000) if desc_raw else None
                    decision_date = _parse_rfc2822(pub_date)

                    jd = JudicialDecision(
                        jurisdiction_id=jurisdiction_id,
                        source_id=source_id,
                        court=f"{state_abbr} State Court ({feed_name})",
                        title=title[:2000],
                        summary=summary,
                        decision_date=decision_date,
                        opinion_type="summary",
                        opinion_url=link or None,
                    )
                    db.add(jd)
                    results.append({
                        "type": "judicial",
                        "state": state_abbr,
                        "source": feed_name,
                        "title": title[:80],
                    })

                if results:
                    await db.commit()

            logger.debug(
                "Supplemental feed %s (%s): %d new entries",
                feed_name,
                state_abbr,
                len(results),
            )
        except ET.ParseError:
            logger.debug("Supplemental feed %s: XML parse error", feed_name)
        except Exception:
            logger.debug(
                "Supplemental feed %s: error polling",
                feed_name,
                exc_info=True,
            )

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
    def _next_rotation_batch() -> list[str]:
        global _rotation_index  # noqa: PLW0603
        start = _rotation_index % len(ALL_STATES)
        end = start + STATES_PER_POLL
        states = ALL_STATES[start:end]
        if end > len(ALL_STATES):
            states += ALL_STATES[: end - len(ALL_STATES)]
        _rotation_index = end % len(ALL_STATES)
        return states


def _parse_rfc2822(val: str) -> datetime | None:
    """Parse RFC-2822 date strings commonly found in RSS pubDate fields."""
    if not val:
        return None
    from email.utils import parsedate_to_datetime
    try:
        dt = parsedate_to_datetime(val)
        return dt.replace(tzinfo=None)
    except (ValueError, TypeError):
        return None
