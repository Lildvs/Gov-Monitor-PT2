"""Tests for scheduler integration -- broadcast and worker registration."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

from app.workers.scheduler import _broadcast_update


class TestBroadcastUpdate:
    @pytest.mark.asyncio
    async def test_broadcast_sends_to_redis(self):
        mock_redis = AsyncMock()
        mock_redis.publish = AsyncMock()

        with patch("app.workers.scheduler.aioredis") as mock_aioredis:
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__ = AsyncMock(return_value=mock_redis)
            mock_ctx.__aexit__ = AsyncMock(return_value=False)
            mock_aioredis.from_url.return_value = mock_ctx

            await _broadcast_update("congress_gov", 5)

            mock_redis.publish.assert_called_once()
            call_args = mock_redis.publish.call_args
            assert call_args[0][0] == "govdashboard:ws"
            import json
            payload = json.loads(call_args[0][1])
            assert payload["type"] == "data_update"
            assert payload["source"] == "congress_gov"
            assert payload["count"] == 5

    @pytest.mark.asyncio
    async def test_broadcast_handles_redis_failure(self):
        with patch("app.workers.scheduler.aioredis") as mock_aioredis:
            mock_aioredis.from_url.side_effect = ConnectionError("Redis down")
            await _broadcast_update("test", 1)
