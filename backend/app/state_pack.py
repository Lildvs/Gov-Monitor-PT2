"""Optional dependency shim for the commercial state-pack.

Public callers MUST import from this module instead of governor_configs
directly. When the state-pack is not installed, this module exposes empty
stubs and logs a single startup notice; the federal-only build keeps working.

Public surface:
    STATE_PACK_AVAILABLE: bool
    STATE_PACK_VERSION: str | None
    STATE_CONFIGS: dict[str, StateScraperConfig]
    GovernorTerm: type | None
    StateScraperConfig: type | None
    load_governor_overrides() -> int
    get_state_agencies_path() -> Traversable | None
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

try:
    from govmonitor_state_pack import (
        STATE_CONFIGS,
        GovernorTerm,
        StateScraperConfig,
        get_state_agencies_path,
        load_governor_overrides,
        __version__ as STATE_PACK_VERSION,
    )

    STATE_PACK_AVAILABLE = True
    logger.info(
        "State-pack loaded (v%s): %d state configs available",
        STATE_PACK_VERSION,
        len(STATE_CONFIGS),
    )
except ImportError:
    STATE_PACK_AVAILABLE = False
    STATE_PACK_VERSION = None
    STATE_CONFIGS: dict[str, Any] = {}
    GovernorTerm = None
    StateScraperConfig = None

    async def load_governor_overrides() -> int:
        return 0

    def get_state_agencies_path():
        return None

    logger.warning(
        "State-pack not installed - state workers disabled. "
        "Install the commercial state-pack to enable 50-state coverage. "
        "Public framework continues with federal coverage only. "
        "See COMMERCIAL.md for licensing."
    )

__all__ = [
    "STATE_PACK_AVAILABLE",
    "STATE_PACK_VERSION",
    "STATE_CONFIGS",
    "GovernorTerm",
    "StateScraperConfig",
    "get_state_agencies_path",
    "load_governor_overrides",
]
