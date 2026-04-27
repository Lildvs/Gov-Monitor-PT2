"""Pytest fixtures: AsyncClient (ASGI) and async SQLite session for API tests."""

from collections.abc import AsyncIterator
from importlib.util import find_spec

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — register models on metadata
from app.database import Base, get_db
from app.main import app
from app.models.bill import Bill

_STATE_PACK_AVAILABLE = find_spec("govmonitor_state_pack") is not None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Auto-skip tests marked ``requires_state_pack`` when the package is missing.

    Centralises the gate so individual tests don't repeat boilerplate, and so
    the public CI (which intentionally runs without the commercial state-pack)
    skips cleanly with a single, consistent reason string.
    """
    if _STATE_PACK_AVAILABLE:
        return
    skip_marker = pytest.mark.skip(
        reason="govmonitor-state-pack not installed; commercial add-on required.",
    )
    for item in items:
        if "requires_state_pack" in item.keywords:
            item.add_marker(skip_marker)


def _drop_postgres_only_bill_fts_index() -> None:
    """SQLite cannot create the GIN/tsvector index; remove it before create_all."""
    table = Bill.__table__
    to_drop = {ix for ix in table.indexes if ix.name == "ix_bills_title_summary_fts"}
    table.indexes.difference_update(to_drop)


def _coerce_postgres_only_types() -> None:
    """Swap PostgreSQL-only column types for SQLite-compatible variants.

    Currently only ``organization_feeds.parser_config`` (JSONB) and any
    other JSONB columns we add later. This is one-time monkeypatching of
    the SQLAlchemy ``Type`` so the ``Base.metadata.create_all`` step in
    the engine fixture can succeed against in-memory SQLite.
    """
    from sqlalchemy import JSON
    from sqlalchemy.dialects.postgresql import JSONB

    from app.database import Base

    for table in Base.metadata.tables.values():
        for col in table.columns:
            if isinstance(col.type, JSONB):
                col.type = JSON()


@pytest_asyncio.fixture
async def engine():
    _drop_postgres_only_bill_fts_index()
    _coerce_postgres_only_types()
    eng = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def db_session(engine) -> AsyncIterator[AsyncSession]:
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture(name="db_engine")
async def _db_engine_alias(engine):
    """Alias for tests that expect a SQLAlchemy async engine named db_engine."""
    return engine


@pytest_asyncio.fixture
async def client(engine) -> AsyncIterator[AsyncClient]:
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
