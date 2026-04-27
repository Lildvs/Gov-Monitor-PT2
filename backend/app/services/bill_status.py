"""Bill lifecycle classification + status walker.

Single source of truth for:

  * ``classify_action()``  - Map a raw action string (Congress.gov text,
    OpenStates ``classification`` slug, LegiScan ``action`` text, etc.) to
    a normalized lifecycle stage. Combines DB-backed
    ``bill_action_normalization`` rows with a regex fallback so we never
    return ``None`` for obvious matches just because the seed table
    happens to be missing a wording variant.

  * ``derive_bill_status()`` - Given a bill + the full ordered list of
    its actions, return the highest-rank lifecycle stage observed.
    Honors the **no-walk-backward invariant**: once a bill has been
    ``passed_chamber`` we never let an out-of-order ``in_committee``
    referral knock it back to committee.

  * ``set_bill_status()`` - Mutate ``bill.status`` and bump
    ``status_changed_at`` only when the new status materially differs
    from the current one. Workers call this AFTER upserting actions.

The stage names match the kanban columns the frontend renders, plus a
few terminal states (``signed``, ``enacted``) we collapse to ``passed``
when writing back to ``bills.status`` (the model's column was originally
sized for the legacy LegiScan vocabulary).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from functools import lru_cache
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill import Bill, BillAction
from app.models.bill_action_normalization import BillActionNormalization

# Lifecycle ordering. Higher = further along the pipeline. Used by the walker
# to enforce the "no walk backward" invariant.
STAGE_ORDER: dict[str, int] = {
    "n/a": 0,
    "introduced": 10,
    "in_committee": 20,
    "passed_chamber": 30,
    "engrossed": 30,
    "passed_both": 40,
    "enrolled": 45,
    "passed": 50,
    "signed": 55,
    "enacted": 60,
    "vetoed": 70,
    "failed": 70,
}

# Stages we actually persist into ``bills.status``. Anything beyond
# ``passed`` collapses to ``passed`` (kanban column "Enacted/Signed").
_PERSISTED_STAGES: set[str] = {
    "introduced",
    "in_committee",
    "engrossed",
    "enrolled",
    "passed",
    "vetoed",
    "failed",
}

# Terminal stages cannot be "uncomputed" by a later procedural action; once
# a vote is recorded as failed we don't want a clerical follow-up note to
# reset us to ``introduced``.
_TERMINAL_STAGES: set[str] = {"vetoed", "failed", "enacted", "passed", "signed"}

# Regex fallback when the DB lookup misses. Patterns are evaluated in order
# and the FIRST match wins, so list specific patterns before generic ones.
_REGEX_FALLBACK: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bvetoed?\b", re.I), "vetoed"),
    (re.compile(r"pocket\s*veto", re.I), "vetoed"),
    (re.compile(r"became\s+(public\s+)?law", re.I), "enacted"),
    (re.compile(r"signed\s+by\s+(the\s+)?(president|governor)", re.I), "signed"),
    (re.compile(r"\bsigned\b", re.I), "signed"),
    (re.compile(r"\bchaptered\b", re.I), "enacted"),
    (re.compile(r"presented\s+to\s+(the\s+)?(president|governor)", re.I), "enrolled"),
    (re.compile(r"sent\s+to\s+(the\s+)?(president|governor)", re.I), "enrolled"),
    (re.compile(r"\benrolled\b", re.I), "enrolled"),
    (re.compile(r"passed[\s/]+(house|senate|assembly)", re.I), "passed_chamber"),
    (re.compile(r"passed\s+(third|3rd)\s+reading", re.I), "passed_chamber"),
    (re.compile(r"\bengrossed\b", re.I), "passed_chamber"),
    (re.compile(r"committee\s+failure", re.I), "in_committee"),
    (re.compile(r"reported\s+by\s+(the\s+)?committee", re.I), "in_committee"),
    (re.compile(r"referred\s+to\s+(the\s+)?(sub)?committee", re.I), "in_committee"),
    (re.compile(r"committee\s+(consideration|mark[- ]up|hearing)", re.I), "in_committee"),
    (re.compile(r"\bin\s+committee\b", re.I), "in_committee"),
    (re.compile(r"\bfailed?\b", re.I), "failed"),
    (re.compile(r"\bdied\b", re.I), "failed"),
    (re.compile(r"introduced\s+in\s+(house|senate|assembly)", re.I), "introduced"),
    (re.compile(r"\bintroduction\b|\bintroduced\b|\bfiled?\b", re.I), "introduced"),
    (re.compile(r"\bprefiled\b", re.I), "introduced"),
    (re.compile(r"first\s+reading", re.I), "introduced"),
]


def _norm_for_lookup(value: str) -> str:
    return value.strip().lower()


@lru_cache(maxsize=1024)
def _regex_classify(text_value: str) -> str | None:
    for pattern, stage in _REGEX_FALLBACK:
        if pattern.search(text_value):
            return stage
    return None


async def _load_normalization_index(
    session: AsyncSession,
) -> dict[tuple[str, str], str]:
    """Cache-friendly snapshot of the normalization table."""

    result = await session.execute(
        select(
            BillActionNormalization.source,
            BillActionNormalization.raw_action,
            BillActionNormalization.normalized_stage,
        )
    )
    return {
        (row.source.lower(), _norm_for_lookup(row.raw_action)): row.normalized_stage
        for row in result.all()
    }


async def classify_action(
    raw_action: str | None,
    *,
    source: str,
    session: AsyncSession,
    index: dict[tuple[str, str], str] | None = None,
) -> str | None:
    """Return the normalized lifecycle stage for ``raw_action``.

    Lookup order:

      1. Exact (source, lowercased raw) match in
         ``bill_action_normalization``.
      2. Cross-source exact match (e.g. an OpenStates classification slug
         that happens to match the LegiScan text).
      3. Regex fallback (handles long-form Congress.gov clerk language).
      4. ``None`` for unknown actions (caller decides the default).
    """

    if not raw_action:
        return None
    needle = _norm_for_lookup(raw_action)

    if index is None:
        index = await _load_normalization_index(session)

    if (source.lower(), needle) in index:
        return index[(source.lower(), needle)]

    for (_, raw), stage in index.items():
        if raw == needle:
            return stage

    return _regex_classify(raw_action)


def _stage_rank(stage: str | None) -> int:
    if stage is None:
        return -1
    return STAGE_ORDER.get(stage, -1)


def _to_persisted(stage: str) -> str:
    if stage in _PERSISTED_STAGES:
        return stage
    if stage in {"signed", "enacted"}:
        return "passed"
    if stage == "passed_chamber":
        return "engrossed"
    if stage == "passed_both":
        return "enrolled"
    return stage


async def derive_bill_status(
    bill: Bill,
    actions: Iterable[BillAction],
    *,
    session: AsyncSession,
    source: str,
    index: dict[tuple[str, str], str] | None = None,
) -> str | None:
    """Walk the bill's actions and return the canonical persisted status.

    Honors:

      * **No walk backward**: once a higher rank has been observed we never
        return to a lower rank. A late ``Referred to Committee`` after a
        ``Passed Senate`` is a clerical no-op for status purposes.
      * **Terminal stickiness**: ``vetoed`` / ``failed`` / ``enacted``
        cannot be undone by a later non-terminal action.
      * **Source priority**: prefer ``action_type`` if already classified
        (cheap, no DB lookup); fall back to ``description``.
    """

    if index is None:
        index = await _load_normalization_index(session)

    sorted_actions = sorted(
        actions,
        key=lambda a: (a.action_date or datetime.min, a.id or 0),
    )

    best_stage: str | None = None
    best_rank = -1

    for action in sorted_actions:
        candidate = action.action_type or await classify_action(
            action.description,
            source=source,
            session=session,
            index=index,
        )
        if candidate is None:
            continue
        candidate_rank = _stage_rank(candidate)
        if candidate_rank > best_rank:
            best_rank = candidate_rank
            best_stage = candidate
        if candidate in _TERMINAL_STAGES:
            best_stage = candidate
            break

    if best_stage is None:
        return None
    return _to_persisted(best_stage)


def set_bill_status(
    bill: Bill,
    new_status: str | None,
    *,
    when: datetime | None = None,
) -> bool:
    """Apply ``new_status`` honoring the no-walk-backward invariant.

    Returns ``True`` if ``bill.status`` (or ``status_changed_at``) was
    actually mutated, ``False`` otherwise. Callers use the return value to
    decide whether to ``flush()`` immediately.
    """

    if new_status is None:
        return False

    new_rank = _stage_rank(new_status)
    cur_rank = _stage_rank(bill.status)

    # No walk backward unless the current value was unknown.
    if cur_rank >= 0 and new_rank >= 0 and new_rank < cur_rank:
        return False

    changed = False
    if bill.status != new_status:
        bill.status = new_status
        changed = True

    if changed or bill.status_changed_at is None:
        bill.status_changed_at = (when or datetime.now(timezone.utc)).replace(tzinfo=None)
        changed = True

    return changed


__all__ = [
    "STAGE_ORDER",
    "classify_action",
    "derive_bill_status",
    "set_bill_status",
]
