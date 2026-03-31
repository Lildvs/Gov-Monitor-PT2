"""Tests for search endpoint."""

from __future__ import annotations

import pytest


class TestSearchEndpoint:
    @pytest.mark.asyncio
    async def test_search_returns_empty_list(self, client):
        response = await client.get("/search/?q=nonexistent")
        assert response.status_code == 200
        assert response.json() == []

    @pytest.mark.asyncio
    async def test_search_requires_query(self, client):
        response = await client.get("/search/")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_search_with_type_filter(self, client):
        response = await client.get("/search/?q=test&types=bill,eo")
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    @pytest.mark.asyncio
    async def test_search_with_limit(self, client):
        response = await client.get("/search/?q=test&limit=10")
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    @pytest.mark.asyncio
    async def test_search_rejects_empty_query(self, client):
        response = await client.get("/search/?q=")
        assert response.status_code == 422
