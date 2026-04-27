"""Tests for data retention task."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.bill import Bill
from app.models.jurisdiction import Jurisdiction
from app.tasks.data_retention import (
    ARCHIVE_DAYS,
    BILL_DEAD_RETENTION_DAYS,
    run_data_retention,
)


class TestDataRetentionConfig:
    def test_archive_days_is_three_years(self):
        assert ARCHIVE_DAYS == 365 * 3

    def test_archive_days_positive(self):
        assert ARCHIVE_DAYS > 0

    def test_bill_dead_retention_is_six_months(self):
        assert BILL_DEAD_RETENTION_DAYS == 30 * 6


@pytest.mark.asyncio
async def test_retention_deletes_old_dead_bill(engine):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        juris = Jurisdiction(name="Federal", abbreviation="US", type="federal")
        db.add(juris)
        await db.flush()

        old = Bill(
            jurisdiction_id=juris.id,
            source_id="legiscan:dead",
            bill_number="X 1",
            title="Old failed",
            status="failed",
            status_changed_at=datetime.utcnow() - timedelta(days=BILL_DEAD_RETENTION_DAYS + 5),
        )
        fresh = Bill(
            jurisdiction_id=juris.id,
            source_id="legiscan:fresh",
            bill_number="X 2",
            title="Fresh failed",
            status="failed",
            status_changed_at=datetime.utcnow() - timedelta(days=10),
        )
        active = Bill(
            jurisdiction_id=juris.id,
            source_id="legiscan:active",
            bill_number="X 3",
            title="Active",
            status="introduced",
            status_changed_at=datetime.utcnow() - timedelta(days=BILL_DEAD_RETENTION_DAYS + 5),
        )
        db.add_all([old, fresh, active])
        await db.commit()

    with patch("app.tasks.data_retention.async_session", lambda: factory()):
        result = await run_data_retention()

    assert result.get("bills") == 1
    async with factory() as db:
        remaining = (await db.execute(
            select(Bill.source_id).order_by(Bill.source_id),
        )).scalars().all()
    assert "legiscan:dead" not in remaining
    assert "legiscan:fresh" in remaining
    assert "legiscan:active" in remaining


@pytest.mark.asyncio
async def test_retention_falls_back_to_last_action_date(engine):
    """Legacy rows whose status_changed_at was never populated should still be reaped."""
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        juris = Jurisdiction(name="California", abbreviation="CA", type="state")
        db.add(juris)
        await db.flush()
        legacy = Bill(
            jurisdiction_id=juris.id,
            source_id="openstates:legacy",
            bill_number="A 1",
            title="Legacy vetoed",
            status="vetoed",
            status_changed_at=None,
            last_action_date=datetime.utcnow() - timedelta(days=BILL_DEAD_RETENTION_DAYS + 200),
        )
        db.add(legacy)
        await db.commit()

    with patch("app.tasks.data_retention.async_session", lambda: factory()):
        result = await run_data_retention()
    assert result.get("bills") == 1
