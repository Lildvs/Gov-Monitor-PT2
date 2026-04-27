import pytest


@pytest.mark.asyncio
async def test_root(client):
    resp = await client.get("/")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_bills_empty(client):
    resp = await client.get("/bills/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_executive_orders_empty(client):
    resp = await client.get("/executive-orders/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_regulatory_empty(client):
    resp = await client.get("/regulatory/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_guidance_empty(client):
    resp = await client.get("/guidance/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_judicial_empty(client):
    resp = await client.get("/judicial/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_media_empty(client):
    resp = await client.get("/media/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_interviews_empty(client):
    resp = await client.get("/interviews/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_jurisdictions_empty(client):
    resp = await client.get("/jurisdictions/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_organizations_empty(client):
    resp = await client.get("/organizations/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_military_directives_empty(client):
    resp = await client.get("/military/directives")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_military_personnel_empty(client):
    resp = await client.get("/military/personnel")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_contracts_empty(client):
    resp = await client.get("/contracts/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_testimony_empty(client):
    resp = await client.get("/testimony/")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_stats(client):
    resp = await client.get("/stats/")
    assert resp.status_code == 200
    data = resp.json()
    for key in (
        "bills",
        "executive_orders",
        "regulatory_actions",
        "guidance_documents",
        "judicial_decisions",
        "press_events",
        "interviews",
        "jurisdictions",
        "organizations",
    ):
        assert key in data, f"missing expected key {key!r} in stats response"


@pytest.mark.asyncio
async def test_bill_not_found(client):
    resp = await client.get("/bills/999")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_organization_not_found(client):
    resp = await client.get("/organizations/999")
    assert resp.status_code == 404
