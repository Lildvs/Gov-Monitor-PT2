"""Tests for cross-references endpoint."""

from __future__ import annotations

import pytest
from app.routers.cross_references import BILL_NUMBER_RE


class TestCrossReferencesEndpoint:
    @pytest.mark.asyncio
    async def test_list_empty(self, client):
        response = await client.get("/cross-references/")
        assert response.status_code == 200
        assert response.json() == []

    @pytest.mark.asyncio
    async def test_create_cross_reference(self, client):
        body = {
            "source_type": "executive_order",
            "source_entity_id": 1,
            "target_type": "bill",
            "target_entity_id": 2,
            "relationship_type": "references",
        }
        response = await client.post("/cross-references/", json=body)
        assert response.status_code == 201
        data = response.json()
        assert data["source_type"] == "executive_order"
        assert data["target_type"] == "bill"
        assert data["relationship_type"] == "references"
        assert "id" in data

    @pytest.mark.asyncio
    async def test_delete_nonexistent(self, client):
        response = await client.delete("/cross-references/99999")
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_detect_no_bill_numbers(self, client):
        response = await client.post("/cross-references/detect?text=no+bills+here")
        assert response.status_code == 200
        assert response.json() == []


class TestBillNumberRegex:
    def test_matches_hr(self):
        matches = BILL_NUMBER_RE.findall("See H.R. 1234 for details")
        assert len(matches) == 1
        assert matches[0][1] == "1234"

    def test_matches_s(self):
        matches = BILL_NUMBER_RE.findall("S. 567 was introduced")
        assert len(matches) == 1
        assert matches[0][1] == "567"

    def test_matches_joint_resolution(self):
        matches = BILL_NUMBER_RE.findall("H.J. Res. 42 passed")
        assert len(matches) == 1

    def test_matches_multiple(self):
        matches = BILL_NUMBER_RE.findall("Both H.R. 100 and S. 200 are relevant")
        assert len(matches) == 2

    def test_no_match(self):
        matches = BILL_NUMBER_RE.findall("No bill numbers here")
        assert len(matches) == 0
