"""Tests for the bill lifecycle classification + walker service."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.models.bill import Bill, BillAction
from app.models.bill_action_normalization import BillActionNormalization
from app.models.jurisdiction import Jurisdiction
from app.services.bill_status import (
    classify_action,
    derive_bill_status,
    set_bill_status,
)


@pytest.fixture(autouse=True)
def _clear_regex_cache():
    """The regex classifier memoizes module-wide; clear between tests."""
    from app.services.bill_status import _regex_classify

    _regex_classify.cache_clear()


async def _seed_juris_and_norms(db_session):
    juris = Jurisdiction(name="Federal", abbreviation="US", type="federal")
    db_session.add(juris)
    db_session.add_all([
        BillActionNormalization(
            source="congress_gov",
            raw_action="Introduced in House",
            normalized_stage="introduced",
            confidence=1.0,
        ),
        BillActionNormalization(
            source="congress_gov",
            raw_action="Passed Senate",
            normalized_stage="passed_chamber",
            confidence=1.0,
        ),
        BillActionNormalization(
            source="legiscan",
            raw_action="Vetoed",
            normalized_stage="vetoed",
            confidence=1.0,
        ),
    ])
    await db_session.commit()
    return juris


@pytest.mark.asyncio
async def test_classify_action_uses_db_index_first(db_session):
    await _seed_juris_and_norms(db_session)
    stage = await classify_action(
        "Introduced in House",
        source="congress_gov",
        session=db_session,
    )
    assert stage == "introduced"


@pytest.mark.asyncio
async def test_classify_action_falls_back_to_regex(db_session):
    await _seed_juris_and_norms(db_session)
    stage = await classify_action(
        "Mr. Smith introduced the bill before lunch",
        source="congress_gov",
        session=db_session,
    )
    assert stage == "introduced"


@pytest.mark.asyncio
async def test_classify_action_returns_none_for_unknown(db_session):
    await _seed_juris_and_norms(db_session)
    stage = await classify_action(
        "asdf qwerty 12345",
        source="congress_gov",
        session=db_session,
    )
    assert stage is None


@pytest.mark.asyncio
async def test_derive_bill_status_walks_forward(db_session):
    juris = await _seed_juris_and_norms(db_session)
    bill = Bill(
        jurisdiction_id=juris.id,
        source_id="congress:118-HR-1",
        bill_number="HR 1",
        title="Test",
        status="introduced",
    )
    db_session.add(bill)
    await db_session.flush()

    actions = [
        BillAction(
            bill_id=bill.id,
            action_date=datetime(2025, 1, 5),
            action_type=None,
            description="Introduced in House",
        ),
        BillAction(
            bill_id=bill.id,
            action_date=datetime(2025, 2, 10),
            action_type=None,
            description="Referred to the Committee on Foo",
        ),
        BillAction(
            bill_id=bill.id,
            action_date=datetime(2025, 4, 1),
            action_type=None,
            description="Passed Senate",
        ),
    ]
    db_session.add_all(actions)
    await db_session.flush()

    derived = await derive_bill_status(
        bill, actions, session=db_session, source="congress_gov",
    )
    assert derived == "engrossed"


@pytest.mark.asyncio
async def test_derive_bill_status_no_walk_backward(db_session):
    juris = await _seed_juris_and_norms(db_session)
    bill = Bill(
        jurisdiction_id=juris.id,
        source_id="congress:118-HR-2",
        bill_number="HR 2",
        title="Test",
        status="engrossed",
    )
    db_session.add(bill)
    await db_session.flush()

    # A late clerical "Referred to the Committee" must not knock us back.
    actions = [
        BillAction(
            bill_id=bill.id,
            action_date=datetime(2025, 5, 1),
            action_type="passed_chamber",
            description="Passed Senate",
        ),
        BillAction(
            bill_id=bill.id,
            action_date=datetime(2025, 6, 1),
            action_type=None,
            description="Referred to the Committee on Conference",
        ),
    ]
    db_session.add_all(actions)
    await db_session.flush()

    derived = await derive_bill_status(
        bill, actions, session=db_session, source="congress_gov",
    )
    assert derived == "engrossed"


@pytest.mark.asyncio
async def test_derive_bill_status_terminal_stickiness(db_session):
    juris = await _seed_juris_and_norms(db_session)
    bill = Bill(
        jurisdiction_id=juris.id,
        source_id="legiscan:99",
        bill_number="HB 99",
        title="Test",
        status="introduced",
    )
    db_session.add(bill)
    await db_session.flush()

    actions = [
        BillAction(
            bill_id=bill.id,
            action_date=datetime(2025, 1, 1),
            action_type="introduced",
            description="Introduced",
        ),
        BillAction(
            bill_id=bill.id,
            action_date=datetime(2025, 2, 1),
            action_type=None,
            description="Vetoed",
        ),
        BillAction(
            bill_id=bill.id,
            action_date=datetime(2025, 3, 1),
            action_type=None,
            description="Some clerical update",
        ),
    ]
    db_session.add_all(actions)
    await db_session.flush()

    derived = await derive_bill_status(
        bill, actions, session=db_session, source="legiscan",
    )
    assert derived == "vetoed"


def test_set_bill_status_updates_when_changed():
    bill = Bill(
        jurisdiction_id=1,
        source_id="x",
        bill_number="HR 1",
        title="t",
        status="introduced",
    )
    when = datetime(2025, 6, 1)
    changed = set_bill_status(bill, "engrossed", when=when)
    assert changed is True
    assert bill.status == "engrossed"
    assert bill.status_changed_at == when


def test_set_bill_status_blocks_walk_backward():
    bill = Bill(
        jurisdiction_id=1,
        source_id="x",
        bill_number="HR 1",
        title="t",
        status="engrossed",
        status_changed_at=datetime(2025, 5, 1),
    )
    changed = set_bill_status(bill, "in_committee", when=datetime(2025, 6, 1))
    assert changed is False
    assert bill.status == "engrossed"
    assert bill.status_changed_at == datetime(2025, 5, 1)


def test_set_bill_status_noop_when_status_unchanged_and_timestamp_present():
    bill = Bill(
        jurisdiction_id=1,
        source_id="x",
        bill_number="HR 1",
        title="t",
        status="introduced",
        status_changed_at=datetime(2025, 5, 1),
    )
    changed = set_bill_status(bill, "introduced", when=datetime(2025, 6, 1))
    assert changed is False
    assert bill.status_changed_at == datetime(2025, 5, 1)
