from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.schemas.bill import BillResponse
from app.schemas.health import HealthResponse
from app.schemas.jurisdiction import JurisdictionCreate
from app.schemas.organization import OrganizationCreate
from app.schemas.stats import StatsResponse, WindowCounts


def test_jurisdiction_create_valid():
    j = JurisdictionCreate(name="Test", abbreviation="TS", type="state")
    assert j.name == "Test"


def test_jurisdiction_create_missing_required():
    with pytest.raises(ValidationError):
        JurisdictionCreate(name="Test")  # missing abbreviation and type


def test_organization_create():
    o = OrganizationCreate(name="Test Org", org_type="independent_agency", is_active=True)
    assert o.org_type == "independent_agency"
    assert o.abbreviation is None


def test_bill_response():
    now = datetime.now(UTC)
    b = BillResponse(
        id=1,
        jurisdiction_id=1,
        bill_number="HR1",
        title="Test",
        status="introduced",
        source_id="test:1",
        summary=None,
        introduced_date=None,
        last_action_date=None,
        chamber=None,
        session=None,
        subjects=None,
        full_text_url=None,
        created_at=now,
        updated_at=now,
    )
    assert b.source_id == "test:1"


def test_stats_response():
    z = WindowCounts(last_7_days=0, last_30_days=0, last_90_days=0)
    s = StatsResponse(
        bills=z,
        executive_orders=z,
        regulatory_actions=z,
        guidance_documents=z,
        judicial_decisions=z,
        press_events=z,
        interviews=z,
        jurisdictions=z,
        organizations=z,
    )
    assert s.organizations.last_90_days == 0


def test_health_response():
    h = HealthResponse(database="ok", redis="ok")
    assert h.database == "ok"
