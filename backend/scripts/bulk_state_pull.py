"""One-shot script to pull bills for ALL states via LegiScan + OpenStates."""

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.workers.legiscan import LegiScanWorker, MAX_MASTERLIST_STATES_PER_POLL, ALL_STATE_ABBRS as LS_STATES
from app.workers.openstates import OpenStatesWorker, ALL_STATE_ABBRS as OS_STATES, BILLS_PER_STATE, RATE_LIMIT_DELAY
from app.config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("bulk_pull")


async def bulk_legiscan():
    """Pull master bill lists for ALL states via LegiScan."""
    worker = LegiScanWorker()

    if not settings.legiscan_api_key.strip():
        logger.error("No LegiScan API key")
        return

    import httpx
    from app.database import async_session
    from sqlalchemy import select
    from app.models.jurisdiction import Jurisdiction

    jurisdiction_map = await worker._build_jurisdiction_map()
    states = [s.upper() for s in LS_STATES]

    logger.info("LegiScan bulk pull: %d states", len(states))

    batch_size = 5
    total_bills = 0

    async with httpx.AsyncClient(timeout=120.0) as client:
        for i in range(0, len(states), batch_size):
            batch = states[i : i + batch_size]
            logger.info("LegiScan batch %d/%d: %s", i // batch_size + 1, (len(states) + batch_size - 1) // batch_size, batch)

            try:
                results = await worker._fetch_master_lists(
                    client, batch, jurisdiction_map,
                )
                total_bills += len(results)
                logger.info("  -> %d bills from batch", len(results))
            except Exception:
                logger.exception("Error in LegiScan batch %s", batch)

            await asyncio.sleep(1.0)

    logger.info("LegiScan bulk pull complete: %d total bills", total_bills)


async def bulk_openstates():
    """Pull recent bills for ALL states via OpenStates."""
    worker = OpenStatesWorker()

    if not settings.openstates_api_key.strip():
        logger.error("No OpenStates API key")
        return

    import httpx
    from datetime import datetime, timedelta

    jurisdiction_map = await worker._build_jurisdiction_map()
    since = (datetime.utcnow() - timedelta(days=30)).strftime("%Y-%m-%d")
    headers = {"X-API-KEY": settings.openstates_api_key}

    logger.info("OpenStates bulk pull: %d states", len(OS_STATES))
    total_bills = 0

    async with httpx.AsyncClient(timeout=60.0) as client:
        for state_abbr in OS_STATES:
            try:
                await asyncio.sleep(RATE_LIMIT_DELAY)

                params = {
                    "jurisdiction": state_abbr,
                    "sort": "updated_desc",
                    "per_page": BILLS_PER_STATE,
                    "page": 1,
                    "updated_since": since,
                }

                response = await client.get(
                    "https://v3.openstates.org/bills",
                    headers=headers,
                    params=params,
                )

                if response.status_code == 429:
                    logger.warning("OpenStates rate limited at %s — stopping", state_abbr)
                    break

                response.raise_for_status()
                payload = response.json()

                bills_raw = payload.get("results", [])
                if not isinstance(bills_raw, list):
                    continue

                jid = jurisdiction_map.get(state_abbr.upper())
                if not jid:
                    continue

                persisted = await worker._persist_bills(bills_raw, jid, state_abbr)
                inserted = sum(1 for r in persisted if r.get("status") == "inserted")
                total_bills += inserted

                if inserted > 0:
                    logger.info("  %s: %d bills inserted", state_abbr.upper(), inserted)

            except Exception:
                logger.exception("OpenStates error for %s", state_abbr)

    logger.info("OpenStates bulk pull complete: %d total bills", total_bills)


async def main():
    logger.info("Starting bulk state data pull...")

    await bulk_legiscan()

    logger.info("--- LegiScan done, starting OpenStates ---")

    await bulk_openstates()

    logger.info("Bulk pull finished.")


if __name__ == "__main__":
    asyncio.run(main())
