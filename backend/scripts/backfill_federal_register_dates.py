"""90-day backfill: fetch Federal Register doc-by-doc to fill new date columns.

For each ``ExecutiveOrder`` and ``RegulatoryAction`` whose ``source_id``
starts with ``federal_register:`` and which was created in the last 90 days,
re-fetch the source document via the FR public API (no key required) and
populate the newly added columns:

  * executive_orders.publication_date
  * regulatory_actions.effective_date

The legacy ``signing_date`` / ``comment_*`` values are also corrected if the
authoritative API value disagrees and the stored value looks empty.

Rate limiting: 1.0 s between requests (well inside FR's documented
"please be polite" guidance, no documented rate cap).

Usage (inside backend container):
    python -m scripts.backfill_federal_register_dates
"""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from sqlalchemy import select

from app.database import async_session
from app.dateutils import parse_iso_event_date
from app.models.executive_order import ExecutiveOrder
from app.models.regulatory_action import RegulatoryAction

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
from app.config import install_log_redaction  # noqa: E402

install_log_redaction()
logger = logging.getLogger("backfill_federal_register")

WINDOW_DAYS = 90
FR_DOC_URL = "https://www.federalregister.gov/api/v1/documents/{doc}.json"
FR_FIELDS = (
    "document_number",
    "type",
    "subtype",
    "signing_date",
    "publication_date",
    "effective_on",
    "comments_close_on",
)
INTER_REQUEST_DELAY = 1.0


def _doc_num(source_id: str) -> str | None:
    if not source_id.startswith("federal_register:"):
        return None
    return source_id.split(":", 1)[1] or None


async def _fetch_doc(client: httpx.AsyncClient, doc: str) -> dict | None:
    params = [("fields[]", f) for f in FR_FIELDS]
    try:
        r = await client.get(FR_DOC_URL.format(doc=doc), params=params, timeout=60.0)
    except httpx.HTTPError as exc:
        logger.warning("FR fetch %s failed: %s", doc, exc)
        return None
    if r.status_code == 404:
        logger.info("FR doc %s no longer exists (404)", doc)
        return None
    if r.status_code != 200:
        logger.warning("FR doc %s HTTP %s", doc, r.status_code)
        return None
    try:
        return r.json()
    except ValueError:
        return None


async def main() -> None:
    cutoff = datetime.utcnow() - timedelta(days=WINDOW_DAYS)
    eo_seen = eo_updated = reg_seen = reg_updated = 0

    async with async_session() as session, httpx.AsyncClient() as client:
        eo_rows = (
            await session.execute(
                select(ExecutiveOrder).where(
                    ExecutiveOrder.source_id.like("federal_register:%"),
                    ExecutiveOrder.created_at >= cutoff,
                ),
            )
        ).scalars().all()
        eo_seen = len(eo_rows)
        for row in eo_rows:
            doc_num = _doc_num(row.source_id)
            if not doc_num:
                continue
            payload = await _fetch_doc(client, doc_num)
            await asyncio.sleep(INTER_REQUEST_DELAY)
            if not payload:
                continue
            pub = parse_iso_event_date(payload.get("publication_date"))
            sign = parse_iso_event_date(payload.get("signing_date")) or pub
            changed = False
            if pub and pub != row.publication_date:
                row.publication_date = pub
                changed = True
            if sign and sign != row.signing_date:
                row.signing_date = sign
                changed = True
            if changed:
                logger.info(
                    "EO id=%d doc=%s pub=%s signing=%s",
                    row.id, doc_num, pub, sign,
                )
                eo_updated += 1

        reg_rows = (
            await session.execute(
                select(RegulatoryAction).where(
                    RegulatoryAction.source_id.like("federal_register:%"),
                    RegulatoryAction.created_at >= cutoff,
                ),
            )
        ).scalars().all()
        reg_seen = len(reg_rows)
        for row in reg_rows:
            doc_num = _doc_num(row.source_id)
            if not doc_num:
                continue
            payload = await _fetch_doc(client, doc_num)
            await asyncio.sleep(INTER_REQUEST_DELAY)
            if not payload:
                continue
            effective = parse_iso_event_date(payload.get("effective_on"))
            comments_close = parse_iso_event_date(payload.get("comments_close_on"))
            pub = parse_iso_event_date(payload.get("publication_date"))
            changed = False
            if effective and effective != row.effective_date:
                row.effective_date = effective
                changed = True
            if pub and pub != row.comment_start_date:
                row.comment_start_date = pub
                changed = True
            type_str = payload.get("type", "")
            if (
                type_str == "Proposed Rule"
                and comments_close
                and comments_close != row.comment_end_date
            ):
                row.comment_end_date = comments_close
                changed = True
            if changed:
                logger.info(
                    "Reg id=%d doc=%s eff=%s comment_start=%s comment_end=%s",
                    row.id, doc_num, effective, pub, comments_close,
                )
                reg_updated += 1

        await session.commit()

    logger.info(
        "FR backfill done: EO seen=%d updated=%d | Reg seen=%d updated=%d",
        eo_seen, eo_updated, reg_seen, reg_updated,
    )


if __name__ == "__main__":
    asyncio.run(main())
