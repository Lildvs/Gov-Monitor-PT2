"""Tests for the dead-bill sweeper task."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.bill import Bill
from app.models.jurisdiction import Jurisdiction
from app.models.legislative_session import LegislativeSession
from app.tasks.dead_bill_sweeper import (
    HEURISTIC_STALE_DAYS,
    _current_congress,
    run_dead_bill_sweeper,
)


def test_current_congress_calculation():
    # 119th Congress runs Jan 3, 2025 — Jan 3, 2027.
    assert _current_congress(datetime(2025, 6, 1)) == 119
    assert _current_congress(datetime(2026, 1, 1)) == 119


@pytest.mark.asyncio
async def test_sweeper_skips_terminal_statuses(engine):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        juris = Jurisdiction(name="California", abbreviation="CA", type="state")
        db.add(juris)
        await db.flush()

        bill = Bill(
            jurisdiction_id=juris.id,
            source_id="legiscan:1",
            bill_number="AB 1",
            title="Test",
            status="vetoed",
            status_changed_at=datetime.utcnow() - timedelta(days=400),
        )
        db.add(bill)
        await db.commit()

    with patch("app.tasks.dead_bill_sweeper.async_session", lambda: factory()):
        counts = await run_dead_bill_sweeper()

    assert counts["by_session"] == 0
    assert counts["by_congress"] == 0
    assert counts["by_heuristic"] == 0


@pytest.mark.asyncio
async def test_sweeper_session_aware_path(engine):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        juris = Jurisdiction(name="Texas", abbreviation="TX", type="state")
        db.add(juris)
        await db.flush()

        db.add(LegislativeSession(
            jurisdiction_id=juris.id,
            session_id="2023R",
            session_name="2023 Regular Session",
            sine_die=True,
            source="legiscan",
        ))
        bill = Bill(
            jurisdiction_id=juris.id,
            source_id="legiscan:42",
            bill_number="HB 1",
            title="Test",
            status="introduced",
            session="2023R",
            last_action_date=datetime(2024, 6, 1),
        )
        db.add(bill)
        await db.commit()

    with patch("app.tasks.dead_bill_sweeper.async_session", lambda: factory()):
        counts = await run_dead_bill_sweeper()

    assert counts["by_session"] == 1
    async with factory() as db:
        row = (await db.execute(
            select(Bill).where(Bill.source_id == "legiscan:42"),
        )).scalar_one()
        assert row.status == "failed"
        assert row.status_changed_at is not None


@pytest.mark.asyncio
async def test_sweeper_federal_congress_end(engine):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        juris = Jurisdiction(name="Federal", abbreviation="US", type="federal")
        db.add(juris)
        await db.flush()

        bill = Bill(
            jurisdiction_id=juris.id,
            source_id="congress:114-HR-1",
            bill_number="HR 1",
            title="Old federal bill",
            status="introduced",
            session="114",
            last_action_date=datetime(2016, 6, 1),
        )
        db.add(bill)
        await db.commit()

    with patch("app.tasks.dead_bill_sweeper.async_session", lambda: factory()):
        counts = await run_dead_bill_sweeper(now=datetime(2025, 6, 1))

    assert counts["by_congress"] == 1
    async with factory() as db:
        row = (await db.execute(
            select(Bill).where(Bill.source_id == "congress:114-HR-1"),
        )).scalar_one()
        assert row.status == "failed"


@pytest.mark.asyncio
async def test_sweeper_heuristic_backstop(engine):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        juris = Jurisdiction(name="Oregon", abbreviation="OR", type="state")
        db.add(juris)
        await db.flush()

        bill = Bill(
            jurisdiction_id=juris.id,
            source_id="openstates:abc",
            bill_number="HB 1",
            title="Test",
            status="introduced",
            last_action_date=datetime.utcnow() - timedelta(days=HEURISTIC_STALE_DAYS + 30),
        )
        db.add(bill)
        await db.commit()

    with patch("app.tasks.dead_bill_sweeper.async_session", lambda: factory()):
        counts = await run_dead_bill_sweeper()

    assert counts["by_heuristic"] == 1
    async with factory() as db:
        row = (await db.execute(
            select(Bill).where(Bill.source_id == "openstates:abc"),
        )).scalar_one()
        assert row.status == "failed"


@pytest.mark.asyncio
async def test_sweeper_skips_recently_active(engine):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        juris = Jurisdiction(name="Oregon", abbreviation="OR", type="state")
        db.add(juris)
        await db.flush()
        bill = Bill(
            jurisdiction_id=juris.id,
            source_id="openstates:fresh",
            bill_number="HB 2",
            title="Active",
            status="introduced",
            last_action_date=datetime.utcnow() - timedelta(days=30),
        )
        db.add(bill)
        await db.commit()

    with patch("app.tasks.dead_bill_sweeper.async_session", lambda: factory()):
        counts = await run_dead_bill_sweeper()

    assert counts["by_heuristic"] == 0
    assert counts["skipped"] == 1
