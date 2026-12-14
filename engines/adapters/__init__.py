"""Runtime adapter registry for optional upstream music engines."""
from .registry import (
    AdapterCapability,
    capabilities_as_dicts,
    probe_all_adapters,
    require_adapter,
)

__all__ = [
    "AdapterCapability",
    "capabilities_as_dicts",
    "probe_all_adapters",
    "require_adapter",
]
