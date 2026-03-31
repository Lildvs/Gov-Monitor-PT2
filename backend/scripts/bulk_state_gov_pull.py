"""One-shot script to pull EOs, press, judicial, regulatory, guidance
for ALL states from governor/state RSS feeds."""

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.workers.state_gov_worker import StateGovWorker, STATE_FEEDS, ALL_STATES, RATE_LIMIT_DELAY

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("bulk_state_gov")


async def main():
    worker = StateGovWorker()
    jurisdiction_map = await worker._build_jurisdiction_map()

    if not jurisdiction_map:
        logger.error("No jurisdictions in database")
        return

    import httpx
    total = {"eo": 0, "regulatory": 0, "judicial": 0, "press": 0, "guidance": 0}
    states_with_data = 0

    async with httpx.AsyncClient(
        timeout=30.0,
        follow_redirects=True,
        headers={"User-Agent": "GovDashboard/1.0"},
    ) as client:
        for state_abbr in ALL_STATES:
            feeds = STATE_FEEDS.get(state_abbr, {})
            if not feeds:
                continue

            jid = jurisdiction_map.get(state_abbr)
            if not jid:
                logger.warning("No jurisdiction for %s", state_abbr)
                continue

            state_count = 0

            for feed_type, feed_list in feeds.items():
                for feed_def in feed_list:
                    feed_url = feed_def["url"]
                    feed_name = feed_def["name"]

                    try:
                        await asyncio.sleep(RATE_LIMIT_DELAY)
                        resp = await client.get(feed_url)
                        if resp.status_code != 200:
                            logger.debug("  %s %s: HTTP %d", state_abbr, feed_name, resp.status_code)
                            continue

                        import feedparser
                        feed = feedparser.parse(resp.text)
                        entries = feed.get("entries", [])

                        results = await worker._persist_entries(
                            entries, jid, state_abbr, feed_url, feed_name, feed_type,
                        )

                        for r in results:
                            total[r["type"]] = total.get(r["type"], 0) + 1
                        state_count += len(results)

                    except Exception:
                        logger.debug("  Error: %s %s", state_abbr, feed_url)

            if state_count > 0:
                states_with_data += 1
                logger.info("%s: %d records", state_abbr, state_count)

    logger.info(
        "Bulk state gov pull complete — %d states with data",
        states_with_data,
    )
    logger.info("  EOs: %d", total.get("eo", 0))
    logger.info("  Regulatory: %d", total.get("regulatory", 0))
    logger.info("  Judicial: %d", total.get("judicial", 0))
    logger.info("  Press: %d", total.get("press", 0))
    logger.info("  Guidance: %d", total.get("guidance", 0))
    logger.info("  Total: %d", sum(total.values()))


if __name__ == "__main__":
    asyncio.run(main())
