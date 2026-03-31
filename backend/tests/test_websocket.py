"""Tests for WebSocket endpoint and ConnectionManager."""

from __future__ import annotations

import pytest
from app.main import app


class TestWebSocketEndpoint:
    @pytest.mark.asyncio
    async def test_ws_endpoint_exists(self, client):
        routes = [r.path for r in app.routes]
        assert "/ws" in routes

    def test_connection_manager_tracks_connections(self):
        from app.websocket import ConnectionManager

        manager = ConnectionManager(redis_url="redis://localhost:6379")
        assert len(manager.active_connections) == 0
