"""One-shot lifecycle backfill for the ``bills`` table.

Three independent passes; each is idempotent and safe to re-run.

  1. ``introduced_date`` backfill: for any bill whose ``introduced_date``
     is NULL but which has at least one action with a non-NULL
     ``action_date``, set ``introduced_date`` to ``MIN(action.action_date)``.
     This recovers the introduction date for the ~thousands of master-list
     and Congress.gov-list rows that were inserted before the worker fixes
     in this changeset.

  2. ``action_type`` classification: walk every ``bill_actions`` row whose
     ``action_type`` is NULL, run its ``description`` through the same
     ``classify_action`` service the workers now use, and persist the
     normalized stage. Hard-coded to a chunk size of 5,000 to keep the
     transaction footprint sensible.

  3. ``status`` walk-forward: for every bill, derive the canonical status
     from its (now-classified) actions and apply
     ``set_bill_status`` (no walk backward, terminal stickiness). This is
     what corrects historical ``introduced``-pinned rows whose actions
     clearly show ``Passed Senate`` / ``Vetoed`` / etc.

Usage (inside backend container):

    python -m scripts.backfill_bill_lifecycle
    python -m scripts.backfill_bill_lifecycle --pass=1
    python -m scripts.backfill_bill_lifecycle --pass=2 --chunk=2000
    python -m scripts.backfill_bill_lifecycle --pass=3 --source=legiscan
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select, update

from app.database import async_session
from app.models.bill import Bill, BillAction
from app.services.bill_status import (
    _load_normalization_index,
    classify_action,
    derive_bill_status,
    set_bill_status,
)

logger = logging.getLogger(__name__)


def _source_for_bill(source_id: str | None) -> str:
    if not source_id:
        return "openstates"
    if source_id.startswith("congress:"):
        return "congress_gov"
    if source_id.startswith("legiscan:"):
        return "legiscan"
    return "openstates"


async def pass1_backfill_introduced(chunk: int = 1000) -> int:
    """Set ``introduced_date = MIN(action_date)`` where currently NULL.

    Chunked by bill id so each transaction holds a small per-row lock
    window and won't deadlock against concurrent worker upserts.
    """
    total = 0
    last_id = 0
    while True:
        async with async_session() as db:
            rows = (await db.execute(
                select(
                    BillAction.bill_id.label("bid"),
                    func.min(BillAction.action_date).label("min_date"),
                )
                .join(Bill, Bill.id == BillAction.bill_id)
                .where(
                    BillAction.action_date.is_not(None),
                    Bill.introduced_date.is_(None),
                    Bill.id > last_id,
                )
                .group_by(BillAction.bill_id)
                .order_by(BillAction.bill_id)
                .limit(chunk),
            )).all()
            if not rows:
                break
            updated = 0
            for row in rows:
                last_id = row.bid
                result = await db.execute(
                    update(Bill)
                    .where(Bill.id == row.bid, Bill.introduced_date.is_(None))
                    .values(introduced_date=row.min_date),
                )
                updated += result.rowcount or 0
            await db.commit()
            total += updated
            logger.info(
                "pass1 (introduced_date): chunk last_id=%d, %d/%d updated, total=%d",
                last_id, updated, len(rows), total,
            )
    logger.info("pass1 (introduced_date): total %d rows updated", total)
    return total


async def pass2_classify_action_types(chunk: int = 5000) -> int:
    """Classify ``description`` for every NULL ``action_type``."""
    async with async_session() as db:
        norm_index = await _load_normalization_index(db)

    total = 0
    last_id = 0
    while True:
        async with async_session() as db:
            rows = (await db.execute(
                select(BillAction.id, BillAction.description, BillAction.bill_id)
                .where(
                    BillAction.action_type.is_(None),
                    BillAction.id > last_id,
                )
                .order_by(BillAction.id)
                .limit(chunk),
            )).all()
            if not rows:
                break

            bill_id_cache: dict[int, str] = {}
            updates = 0
            for row in rows:
                last_id = row.id
                if not row.description:
                    continue
                source = bill_id_cache.get(row.bill_id)
                if source is None:
                    sid = (await db.execute(
                        select(Bill.source_id).where(Bill.id == row.bill_id),
                    )).scalar_one_or_none()
                    source = _source_for_bill(sid)
                    bill_id_cache[row.bill_id] = source

                classified = await classify_action(
                    row.description,
                    source=source,
                    session=db,
                    index=norm_index,
                )
                if classified:
                    await db.execute(
                        update(BillAction)
                        .where(BillAction.id == row.id)
                        .values(action_type=classified),
                    )
                    updates += 1
            await db.commit()
            total += updates
            logger.info(
                "pass2 (action_type): chunk last_id=%d, %d/%d classified",
                last_id, updates, len(rows),
            )

    logger.info("pass2 (action_type): total %d rows updated", total)
    return total


async def pass3_walk_status(source_filter: str | None = None) -> int:
    """Recompute ``Bill.status`` from the (now-classified) actions list."""
    async with async_session() as db:
        norm_index = await _load_normalization_index(db)

    total_changed = 0
    last_id = 0
    chunk = 1000
    while True:
        async with async_session() as db:
            q = (
                select(Bill)
                .where(Bill.id > last_id)
                .order_by(Bill.id)
                .limit(chunk)
            )
            if source_filter:
                q = q.where(Bill.source_id.like(f"{source_filter}:%"))
            bills = (await db.execute(q)).scalars().all()
            if not bills:
                break

            changed = 0
            for bill in bills:
                last_id = bill.id
                actions = (await db.execute(
                    select(BillAction).where(BillAction.bill_id == bill.id),
                )).scalars().all()
                if not actions:
                    continue
                source = _source_for_bill(bill.source_id)
                derived = await derive_bill_status(
                    bill,
                    actions,
                    session=db,
                    source=source,
                    index=norm_index,
                )
                if set_bill_status(bill, derived, when=bill.last_action_date):
                    changed += 1
            await db.commit()
            total_changed += changed
            logger.info(
                "pass3 (status walk): chunk last_id=%d, %d/%d bills changed",
                last_id, changed, len(bills),
            )

    logger.info("pass3 (status walk): total %d bills changed", total_changed)
    return total_changed


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pass",
        dest="which",
        type=int,
        default=0,
        choices=[0, 1, 2, 3],
        help="Run a single pass (0 = all)",
    )
    parser.add_argument("--chunk", type=int, default=5000)
    parser.add_argument(
        "--source",
        type=str,
        default=None,
        help="Limit pass 3 to one source prefix (legiscan, congress, openstates)",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    if args.which in (0, 1):
        await pass1_backfill_introduced()
    if args.which in (0, 2):
        await pass2_classify_action_types(chunk=args.chunk)
    if args.which in (0, 3):
        await pass3_walk_status(source_filter=args.source)


if __name__ == "__main__":
    asyncio.run(main())
