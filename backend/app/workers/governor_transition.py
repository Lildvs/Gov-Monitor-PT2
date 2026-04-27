"""Weekly governor transition checker.

Scans all configured states for upcoming term expirations and fires
a WebSocket alert 60 days before a governor's term ends. Also fires a
persistent manual-update alert if 30 days have passed since term end
with no new governor confirmed.
"""

from __future__ import annotations

import json
import logging
from datetime import date

import redis.asyncio as aioredis
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.models.data_source import DataSourceStatus
from app.workers.base import BaseWorker
from app.state_pack import STATE_CONFIGS, STATE_PACK_AVAILABLE

logger = logging.getLogger(__name__)

TERM_WARNING_DAYS = 60
MANUAL_ALERT_DAYS = 30


class GovernorTransitionWorker(BaseWorker):
    """Weekly check for upcoming governor term expirations."""

    def get_source_name(self) -> str:
        return "governor_transition"

    async def get_schedule(self) -> str:
        return "interval_days=7"

    async def poll(self) -> list[dict]:
        if not STATE_PACK_AVAILABLE:
            logger.debug("governor_transition: state-pack not installed, skipping")
            return []

        results: list[dict] = []
        today = date.today()

        for abbr, config in STATE_CONFIGS.items():
            if config.skip:
                continue

            current = config.current_governor()
            if current.end is None:
                continue

            days_until = (current.end - today).days

            if 0 < days_until <= TERM_WARNING_DAYS:
                await self._broadcast({
                    "type": "governor_transition_warning",
                    "state": abbr,
                    "state_name": config.state_name,
                    "governor": current.name,
                    "term_end": current.end_date,
                    "days_remaining": days_until,
                })
                results.append({
                    "event": "transition_warning",
                    "state": abbr,
                    "days": days_until,
                })

            if days_until < 0:
                days_past = abs(days_until)
                if days_past >= MANUAL_ALERT_DAYS:
                    source_name = f"governor_scraper:{abbr}"
                    has_pending = await self._has_pending_detection(source_name)
                    if not has_pending:
                        await self._broadcast({
                            "type": "governor_manual_update_needed",
                            "state": abbr,
                            "state_name": config.state_name,
                            "governor": current.name,
                            "term_end": current.end_date,
                            "days_overdue": days_past,
                        })
                        results.append({
                            "event": "manual_update_needed",
                            "state": abbr,
                            "days_overdue": days_past,
                        })

        return results

    @staticmethod
    async def _has_pending_detection(source_name: str) -> bool:
        async with async_session() as db:
            result = await db.execute(
                select(DataSourceStatus.pending_governor_count)
                .where(DataSourceStatus.source_name == source_name),
            )
            count = result.scalar_one_or_none()
            return count is not None and count >= 3

    @staticmethod
    async def _broadcast(data: dict) -> None:
        try:
            payload = json.dumps(data)
            async with aioredis.from_url(settings.redis_url) as client:
                await client.publish("govdashboard:ws", payload)
        except Exception:
            logger.warning("Failed to broadcast transition event", exc_info=True)
