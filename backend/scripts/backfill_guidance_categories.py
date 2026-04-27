"""One-shot backfill: populate `category` for existing GuidanceDocument rows.

Safe to re-run.  Only updates rows where `category` is currently NULL or
the heuristic produces a different value than what's stored.

Usage (inside backend container):
    python -m scripts.backfill_guidance_categories
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.database import async_session
from app.models.guidance_document import GuidanceDocument
from app.utils import classify_guidance_category

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("backfill_guidance")


async def main() -> None:
    updated = 0
    inspected = 0

    async with async_session() as session:
        result = await session.execute(select(GuidanceDocument))
        rows = result.scalars().all()
        inspected = len(rows)

        for doc in rows:
            new_cat = classify_guidance_category(doc.title, doc.source_url)
            if doc.category != new_cat:
                logger.info(
                    "doc id=%d: category %r -> %r  (title=%r url=%r)",
                    doc.id,
                    doc.category,
                    new_cat,
                    (doc.title or "")[:80],
                    doc.source_url,
                )
                doc.category = new_cat
                updated += 1

        if updated > 0:
            await session.commit()

    logger.info("Backfill complete: inspected=%d updated=%d", inspected, updated)


if __name__ == "__main__":
    asyncio.run(main())
