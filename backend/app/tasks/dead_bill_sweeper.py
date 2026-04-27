"""Dead-bill detection sweeper.

Hybrid (session-aware where data exists, heuristic backstop otherwise) move
of stale-but-unsigned bills into the ``failed`` lifecycle bucket.

Three independent decision paths run in order; the FIRST one that decides
a given bill is dead wins (mark, log, move on):

  1. **Session-aware (LegiScan, state)**: For state bills carrying a LegiScan
     ``session`` value, look up the matching ``legislative_sessions`` row.
     If ``sine_die`` is true (session has formally adjourned) AND the bill
     is still in a non-terminal stage (``introduced``, ``in_committee``,
     ``engrossed``, ``enrolled``, ``passed_chamber``), mark it ``failed``.

  2. **Congress-end (federal)**: Federal bills die at the end of their
     Congress (every other January). For ``congress:`` source IDs whose
     ``session`` (Congress number) is at least 2 numbers behind the current
     Congress AND whose status is non-terminal, mark ``failed``.

  3. **18-month heuristic backstop**: Catch-all for legislatures we don't
     yet have session metadata for (most OpenStates rows). If
     ``last_action_date`` is older than 18 months AND status is non-terminal,
     mark ``failed``. The 18-month threshold is deliberately conservative —
     biennium states (e.g. Texas) take ~24 months between regular sessions,
     so this preserves the "could still be acted on" headroom while flushing
     genuinely abandoned bills.

Every status flip writes ``status_changed_at = NOW()`` so the 6-month
archive clock (data_retention.py) starts ticking from the sweep itself,
not from whatever ``last_action_date`` happened to be.

Returns a dict for the scheduler/log:

    {"by_session": N, "by_congress": N, "by_heuristic": N, "skipped": N}
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import select

from app.database import async_session
from app.models.bill import Bill
from app.models.jurisdiction import Jurisdiction
from app.models.legislative_session import LegislativeSession
from app.services.bill_status import set_bill_status

logger = logging.getLogger(__name__)

# Stages eligible for "this bill never got across the line" classification.
# Terminal stages (passed/signed/enacted/vetoed/failed) are never re-marked.
NON_TERMINAL_STAGES: Final[set[str]] = {
    "n/a",
    "introduced",
    "in_committee",
    "engrossed",
    "passed_chamber",
    "enrolled",
}

HEURISTIC_STALE_DAYS: Final[int] = 30 * 18
# Federal bills die at the end of each Congress (2-year cycle). We give a
# 1-Congress grace window before flipping just-introduced rows to failed,
# in case our worker spotted a bill before catching up to the new Congress.
FEDERAL_GRACE_CONGRESSES: Final[int] = 2


def _current_congress(now: datetime | None = None) -> int:
    now = now or datetime.utcnow()
    return ((now.year - 1789) // 2) + 1


async def run_dead_bill_sweeper(now: datetime | None = None) -> dict[str, int]:
    """Run all three sweeper paths. Returns a counter dict for logging."""
    when = (now or datetime.utcnow()).replace(microsecond=0)
    counts = {
        "by_session": 0,
        "by_congress": 0,
        "by_heuristic": 0,
        "skipped": 0,
    }

    cutoff_heuristic = when - timedelta(days=HEURISTIC_STALE_DAYS)
    current_congress = _current_congress(when)

    async with async_session() as db:
        # Index of (jurisdiction_id, session_id) -> sine_die for fast lookup.
        session_rows = (await db.execute(
            select(
                LegislativeSession.jurisdiction_id,
                LegislativeSession.session_id,
                LegislativeSession.session_name,
                LegislativeSession.sine_die,
            ).where(LegislativeSession.source == "legiscan"),
        )).all()
        sine_die_index: dict[tuple[int, str], bool] = {
            (r.jurisdiction_id, str(r.session_id)): r.sine_die for r in session_rows
        }
        sine_die_index_by_name: dict[tuple[int, str], bool] = {
            (r.jurisdiction_id, (r.session_name or "").strip()): r.sine_die
            for r in session_rows
            if r.session_name
        }

        federal_id = (await db.execute(
            select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US"),
        )).scalar_one_or_none()

        candidates = (await db.execute(
            select(Bill).where(Bill.status.in_(NON_TERMINAL_STAGES)),
        )).scalars().all()

        for bill in candidates:
            decided = False

            # Path 1: session-aware (LegiScan, state)
            if not decided and bill.session and bill.source_id and bill.source_id.startswith("legiscan:"):
                key = (bill.jurisdiction_id, str(bill.session))
                key_name = (bill.jurisdiction_id, bill.session.strip())
                if sine_die_index.get(key) or sine_die_index_by_name.get(key_name):
                    set_bill_status(bill, "failed", when=when)
                    counts["by_session"] += 1
                    decided = True

            # Path 2: federal Congress-end
            if not decided and federal_id and bill.jurisdiction_id == federal_id and bill.session:
                try:
                    bill_congress = int(str(bill.session).strip())
                except ValueError:
                    bill_congress = None
                if (
                    bill_congress is not None
                    and bill_congress < current_congress - (FEDERAL_GRACE_CONGRESSES - 1)
                ):
                    set_bill_status(bill, "failed", when=when)
                    counts["by_congress"] += 1
                    decided = True

            # Path 3: 18-month heuristic backstop
            if not decided and bill.last_action_date and bill.last_action_date < cutoff_heuristic:
                set_bill_status(bill, "failed", when=when)
                counts["by_heuristic"] += 1
                decided = True

            if not decided:
                counts["skipped"] += 1

        await db.commit()

    flipped = counts["by_session"] + counts["by_congress"] + counts["by_heuristic"]
    logger.info(
        "dead_bill_sweeper: flipped %d rows to failed (session=%d, congress=%d, heuristic=%d, skipped=%d)",
        flipped,
        counts["by_session"],
        counts["by_congress"],
        counts["by_heuristic"],
        counts["skipped"],
    )
    return counts
