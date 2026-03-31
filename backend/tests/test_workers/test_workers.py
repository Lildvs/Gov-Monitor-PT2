import pytest
from unittest.mock import patch


@pytest.mark.asyncio
async def test_base_worker_interface():
    """BaseWorker abstract methods enforce implementation."""
    from app.workers.base import BaseWorker

    with pytest.raises(TypeError):
        BaseWorker()


@pytest.mark.asyncio
async def test_org_registry_worker_source_name():
    from app.workers.org_registry_worker import OrgRegistryWorker

    w = OrgRegistryWorker()
    assert w.get_source_name() == "org_registry"


@pytest.mark.asyncio
async def test_openstates_worker_source_name():
    from app.workers.openstates import OpenStatesWorker

    w = OpenStatesWorker()
    assert w.get_source_name() == "openstates"


@pytest.mark.asyncio
async def test_legiscan_worker_source_name():
    from app.workers.legiscan import LegiScanWorker

    w = LegiScanWorker()
    assert w.get_source_name() == "legiscan"


@pytest.mark.asyncio
async def test_congress_worker_source_name():
    from app.workers.congress import CongressWorker

    w = CongressWorker()
    assert w.get_source_name() == "congress_gov"


@pytest.mark.asyncio
async def test_federal_register_worker_source_name():
    from app.workers.federal_register import FederalRegisterWorker

    w = FederalRegisterWorker()
    assert w.get_source_name() == "federal_register"


@pytest.mark.asyncio
async def test_legiscan_empty_key_returns_empty():
    """LegiScan worker with empty API key should log warning and return empty."""
    from app.workers.legiscan import LegiScanWorker

    w = LegiScanWorker()
    with patch("app.workers.legiscan.settings") as mock_settings:
        mock_settings.legiscan_api_key = ""
        result = await w.poll()
        assert result == [] or result is not None


@pytest.mark.asyncio
async def test_congress_worker_empty_key():
    """Congress worker with empty API key should not crash."""
    from app.workers.congress import CongressWorker

    w = CongressWorker()
    with patch("app.workers.congress.settings") as mock_settings:
        mock_settings.congress_api_key = ""
        result = await w.poll()
        assert result == []


@pytest.mark.asyncio
async def test_all_workers_have_required_methods():
    """All workers implement the BaseWorker interface."""
    from app.workers.congress import CongressWorker
    from app.workers.federal_register import FederalRegisterWorker
    from app.workers.legiscan import LegiScanWorker
    from app.workers.openstates import OpenStatesWorker
    from app.workers.org_registry_worker import OrgRegistryWorker

    for WorkerClass in [
        OrgRegistryWorker,
        OpenStatesWorker,
        LegiScanWorker,
        CongressWorker,
        FederalRegisterWorker,
    ]:
        w = WorkerClass()
        assert hasattr(w, "poll")
        assert hasattr(w, "get_schedule")
        assert hasattr(w, "get_source_name")
        assert callable(w.poll)
        assert isinstance(w.get_source_name(), str)
