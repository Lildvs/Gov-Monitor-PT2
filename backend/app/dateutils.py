"""Shared event-date parsing for collector workers.

All public parsers return naive ``datetime`` instances representing UTC
(or ``None`` on parse failure). Date-only inputs are normalized to noon UTC
to prevent the timeline-rollover bug when the frontend formats with
``toLocaleDateString({timeZone: 'America/New_York'})``.

Parsers never raise on bad input; they log a WARNING and return ``None``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timezone
from email.utils import parsedate_to_datetime
from time import struct_time
from typing import Any

logger = logging.getLogger(__name__)

UTC = timezone.utc


def to_naive_utc(dt: datetime) -> datetime:
    """Normalize ``dt`` to a naive UTC ``datetime``.

    Naive inputs are returned as-is on the assertion that the caller has
    already converted to UTC.
    """
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(UTC).replace(tzinfo=None)


def from_date_only(d: date) -> datetime:
    """Lift a calendar date to noon UTC to survive ET formatting without rolling back."""
    return datetime.combine(d, time(12, 0, 0))


_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_iso_event_date(val: str | None) -> datetime | None:
    """Parse an ISO 8601 datetime, ``YYYY-MM-DD`` date, or trailing-Z form.

    Returns naive UTC. Date-only inputs become noon UTC.
    """
    if val is None:
        return None
    if not isinstance(val, str):
        logger.warning("parse_iso_event_date: non-string input type=%s", type(val).__name__)
        return None
    s = val.strip()
    if not s:
        return None
    try:
        if _DATE_ONLY_RE.match(s):
            return from_date_only(date.fromisoformat(s))
        norm = s.replace("Z", "+00:00") if s.endswith("Z") else s
        dt = datetime.fromisoformat(norm)
    except (ValueError, TypeError) as exc:
        logger.warning("parse_iso_event_date: failed to parse %r: %s", s[:200], exc)
        return None
    if dt.tzinfo is None:
        return dt
    return to_naive_utc(dt)


def parse_rss_event_date(entry: Mapping[str, Any] | dict | None) -> datetime | None:
    """Extract a UTC datetime from a feedparser entry.

    Tries ``published_parsed`` then ``updated_parsed`` (struct_time tuples
    feedparser already emits in UTC). Falls back to RFC 822 string forms.
    """
    if not entry:
        return None
    getter = entry.get if hasattr(entry, "get") else None
    if getter is None:
        return None
    for key in ("published_parsed", "updated_parsed"):
        parsed = getter(key)
        if not parsed:
            continue
        try:
            if hasattr(parsed, "__len__") and len(parsed) >= 6:
                return datetime(*parsed[:6])
        except (TypeError, ValueError) as exc:
            logger.warning("parse_rss_event_date: bad struct_time %r: %s", parsed, exc)
    for key in ("published", "updated"):
        raw = getter(key)
        if not raw or not isinstance(raw, str):
            continue
        dt: datetime | None = None
        # Modern atom/RSS feeds (e.g. gov.texas.gov, USCG) emit ISO 8601;
        # legacy RSS 2.0 emits RFC 822. Try ISO first (stricter), then RFC 822.
        iso_candidate = raw.strip()
        if iso_candidate.endswith("Z"):
            iso_candidate = iso_candidate[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(iso_candidate)
        except ValueError:
            dt = None
        if dt is None:
            try:
                dt = parsedate_to_datetime(raw)
            except (TypeError, ValueError) as exc:
                logger.warning(
                    "parse_rss_event_date: unparseable date %r: %s", raw[:200], exc,
                )
                continue
        if dt is None:
            continue
        return to_naive_utc(dt) if dt.tzinfo else dt
    return None


def parse_html_event_date(text: str | None, fmts: Iterable[str]) -> datetime | None:
    """Parse a date string against a sequence of ``strptime`` formats.

    Formats containing no time directives are normalized to noon UTC.
    """
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    if not s:
        return None
    fmt_list = list(fmts)
    for fmt in fmt_list:
        try:
            dt = datetime.strptime(s, fmt)
        except ValueError:
            continue
        if not any(d in fmt for d in ("%H", "%I", "%X", "%T", "%c")):
            return from_date_only(dt.date())
        if dt.tzinfo is not None:
            return to_naive_utc(dt)
        return dt
    logger.warning("parse_html_event_date: no format matched %r (tried %r)", s[:200], fmt_list)
    return None


_US_HUMAN_DATE_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+"
    r"(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b",
    re.IGNORECASE,
)


def parse_us_human_date(text: str | None) -> datetime | None:
    """Find the first ``Month D, YYYY`` phrase in free text and return noon UTC."""
    if not text or not isinstance(text, str):
        return None
    m = _US_HUMAN_DATE_RE.search(text)
    if not m:
        return None
    try:
        dt = datetime.strptime(f"{m.group(1).title()} {m.group(2)} {m.group(3)}", "%B %d %Y")
    except ValueError as exc:
        logger.warning("parse_us_human_date: failed %r: %s", m.group(0), exc)
        return None
    return from_date_only(dt.date())


def parse_event_date(value: Any, hints: Mapping[str, Any] | None = None) -> datetime | None:
    """Polymorphic dispatcher.

    Accepts string (ISO/date-only), ``datetime``, ``date``, ``struct_time``,
    or feedparser-entry-like mapping. ``hints`` may carry ``{"formats": [...]}``
    to force HTML-style parsing of a string value.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return to_naive_utc(value) if value.tzinfo else value
    if isinstance(value, date):
        return from_date_only(value)
    if isinstance(value, struct_time):
        try:
            return datetime(*value[:6])
        except (TypeError, ValueError):
            return None
    if isinstance(value, Mapping) or hasattr(value, "get"):
        return parse_rss_event_date(value)
    if isinstance(value, str):
        if hints and "formats" in hints:
            return parse_html_event_date(value, hints["formats"])
        return parse_iso_event_date(value)
    if isinstance(value, tuple) and len(value) >= 6:
        try:
            return datetime(*value[:6])
        except (TypeError, ValueError):
            return None
    return None


__all__ = [
    "UTC",
    "from_date_only",
    "parse_event_date",
    "parse_html_event_date",
    "parse_iso_event_date",
    "parse_rss_event_date",
    "parse_us_human_date",
    "to_naive_utc",
]
