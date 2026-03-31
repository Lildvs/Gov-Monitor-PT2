import pytest

from app.seeds.jurisdictions import JURISDICTIONS, seed_jurisdictions


def test_jurisdiction_seed_data_count():
    """52 jurisdictions: 50 states + DC + federal."""
    assert len(JURISDICTIONS) == 52


def test_jurisdiction_seed_has_federal():
    federal = [j for j in JURISDICTIONS if j["type"] == "federal"]
    assert len(federal) == 1
    assert federal[0]["abbreviation"] == "US"


def test_jurisdiction_seed_has_dc():
    dc = [j for j in JURISDICTIONS if j["abbreviation"] == "DC"]
    assert len(dc) == 1


def test_jurisdiction_seed_all_states():
    states = [j for j in JURISDICTIONS if j["type"] == "state"]
    assert len(states) == 50


def test_jurisdiction_seed_unique_abbreviations():
    abbrevs = [j["abbreviation"] for j in JURISDICTIONS]
    assert len(abbrevs) == len(set(abbrevs))


def test_jurisdiction_seed_unique_fips():
    fips = [j["fips_code"] for j in JURISDICTIONS if j["fips_code"] is not None]
    assert len(fips) == len(set(fips))


@pytest.mark.asyncio
async def test_seed_jurisdictions_inserts(db_session):
    count = await seed_jurisdictions(db_session)
    assert count == 52


@pytest.mark.asyncio
async def test_seed_jurisdictions_idempotent(db_session):
    await seed_jurisdictions(db_session)
    count = await seed_jurisdictions(db_session)
    assert count == 0
