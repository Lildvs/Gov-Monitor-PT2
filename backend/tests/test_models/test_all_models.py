import pytest
from sqlalchemy import select, inspect

import app.models  # noqa: F401 — registers all model classes with SQLAlchemy


@pytest.mark.asyncio
async def test_all_tables_created(db_engine):
    """Verify all expected tables exist after create_all."""
    async with db_engine.connect() as conn:
        table_names = await conn.run_sync(
            lambda sync_conn: inspect(sync_conn).get_table_names()
        )
    expected = {
        "jurisdictions", "organizations", "organization_feeds", "officials",
        "bills", "bill_actions", "bill_sponsors", "bill_action_normalization",
        "executive_orders", "regulatory_actions", "guidance_documents",
        "judicial_decisions", "press_events", "interviews",
        "military_directives", "personnel_actions", "congressional_testimony",
        "contract_awards", "foia_releases", "cross_references", "data_source_status",
    }
    assert expected.issubset(set(table_names)), f"Missing: {expected - set(table_names)}"


@pytest.mark.asyncio
async def test_jurisdiction_crud(db_session):
    from app.models.jurisdiction import Jurisdiction
    j = Jurisdiction(name="Test State", abbreviation="TS", type="state", fips_code="99")
    db_session.add(j)
    await db_session.commit()
    result = await db_session.execute(select(Jurisdiction).where(Jurisdiction.abbreviation == "TS"))
    found = result.scalar_one()
    assert found.name == "Test State"
    assert found.fips_code == "99"


@pytest.mark.asyncio
async def test_organization_hierarchy(db_session):
    from app.models.organization import Organization
    parent = Organization(name="Department of Defense", abbreviation="DOD", org_type="executive_department")
    db_session.add(parent)
    await db_session.flush()
    child = Organization(name="US Army", abbreviation="ARMY", org_type="military_branch", parent_id=parent.id)
    db_session.add(child)
    await db_session.commit()
    result = await db_session.execute(select(Organization).where(Organization.abbreviation == "ARMY"))
    army = result.scalar_one()
    assert army.parent_id == parent.id


@pytest.mark.asyncio
async def test_bill_with_actions_and_sponsors(db_session):
    from app.models.jurisdiction import Jurisdiction
    from app.models.bill import Bill, BillAction, BillSponsor
    j = Jurisdiction(name="Federal", abbreviation="US", type="federal")
    db_session.add(j)
    await db_session.flush()
    bill = Bill(jurisdiction_id=j.id, source_id="test:1", bill_number="HR 1", title="Test Bill", status="introduced")
    db_session.add(bill)
    await db_session.flush()
    action = BillAction(bill_id=bill.id, action_type="introduction", description="Introduced")
    sponsor = BillSponsor(bill_id=bill.id, sponsor_type="primary")
    db_session.add_all([action, sponsor])
    await db_session.commit()
    result = await db_session.execute(select(BillAction).where(BillAction.bill_id == bill.id))
    assert len(result.scalars().all()) == 1


@pytest.mark.asyncio
async def test_organization_id_fk_on_existing_models(db_session):
    """Verify organization_id FK exists on updated models."""
    from app.models.jurisdiction import Jurisdiction
    from app.models.organization import Organization
    from app.models.executive_order import ExecutiveOrder
    from app.models.press_event import PressEvent

    j = Jurisdiction(name="Federal", abbreviation="US", type="federal")
    db_session.add(j)
    await db_session.flush()
    org = Organization(name="White House", abbreviation="WH", org_type="office")
    db_session.add(org)
    await db_session.flush()
    eo = ExecutiveOrder(
        jurisdiction_id=j.id, organization_id=org.id,
        source_id="eo:1", title="Test EO", status="signed",
    )
    pe = PressEvent(organization_id=org.id, title="Test Press", source_id="press:1")
    db_session.add_all([eo, pe])
    await db_session.commit()
    result = await db_session.execute(select(ExecutiveOrder).where(ExecutiveOrder.organization_id == org.id))
    assert result.scalar_one().title == "Test EO"


@pytest.mark.asyncio
async def test_source_id_uniqueness(db_session):
    from app.models.jurisdiction import Jurisdiction
    from app.models.bill import Bill
    from sqlalchemy.exc import IntegrityError
    j = Jurisdiction(name="Federal", abbreviation="US", type="federal")
    db_session.add(j)
    await db_session.flush()
    b1 = Bill(jurisdiction_id=j.id, source_id="dup:1", bill_number="HR1", title="Bill 1", status="introduced")
    db_session.add(b1)
    await db_session.commit()
    b2 = Bill(jurisdiction_id=j.id, source_id="dup:1", bill_number="HR2", title="Bill 2", status="introduced")
    db_session.add(b2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_military_directive_crud(db_session):
    from app.models.organization import Organization
    from app.models.military_directive import MilitaryDirective
    org = Organization(name="US Army", abbreviation="ARMY", org_type="military_branch")
    db_session.add(org)
    await db_session.flush()
    md = MilitaryDirective(
        organization_id=org.id, source_id="md:1",
        title="AR 670-1", directive_type="AR", status="active",
    )
    db_session.add(md)
    await db_session.commit()
    result = await db_session.execute(select(MilitaryDirective))
    assert result.scalar_one().directive_type == "AR"


@pytest.mark.asyncio
async def test_contract_award_crud(db_session):
    from app.models.contract_award import ContractAward
    ca = ContractAward(
        source_id="ca:1", title="F-35 Lot 19",
        vendor="Lockheed Martin", amount_cents=1_500_000_000_00,
    )
    db_session.add(ca)
    await db_session.commit()
    result = await db_session.execute(select(ContractAward))
    assert result.scalar_one().amount_cents == 150_000_000_000


@pytest.mark.asyncio
async def test_bill_action_normalization_crud(db_session):
    from app.models.bill_action_normalization import BillActionNormalization
    ban = BillActionNormalization(
        source="congress_gov", raw_action="Introduced in House",
        normalized_stage="introduced", confidence=1.0,
    )
    db_session.add(ban)
    await db_session.commit()
    result = await db_session.execute(select(BillActionNormalization))
    assert result.scalar_one().normalized_stage == "introduced"
