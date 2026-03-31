"""Tests for worker health endpoint."""

from __future__ import annotations

import pytest


class TestWorkerHealthEndpoint:
    @pytest.mark.asyncio
    async def test_returns_empty_list(self, client):
        response = await client.get("/worker-health/")
        assert response.status_code == 200
        assert response.json() == []

    @pytest.mark.asyncio
    async def test_stale_detection(self):
        from datetime import datetime, timedelta
        from app.routers.worker_health import _is_stale
        from unittest.mock import MagicMock

        stale_row = MagicMock()
        stale_row.source_name = "openstates"
        stale_row.last_success_at = datetime.utcnow() - timedelta(hours=100)
        assert _is_stale(stale_row) is True

        fresh_row = MagicMock()
        fresh_row.source_name = "openstates"
        fresh_row.last_success_at = datetime.utcnow() - timedelta(minutes=30)
        assert _is_stale(fresh_row) is False

    @pytest.mark.asyncio
    async def test_stale_when_never_succeeded(self):
        from app.routers.worker_health import _is_stale
        from unittest.mock import MagicMock

        row = MagicMock()
        row.source_name = "congress_gov"
        row.last_success_at = None
        assert _is_stale(row) is True
