"""Health and model-registry endpoints (V0.2-compatible + V0.3 gateway/adapter visibility)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from engines.acoustic.pitch import available_engines
from engines.adapters.registry import capabilities_as_dicts
from model_gateway.gateway import get_model_gateway
from .. import config
from ..schemas import EngineStatus, Health, ModelsResponse

router = APIRouter()


@router.get("/health", response_model=Health)
def health() -> Health:
    return Health(version=config.VERSION, engines=available_engines())


@router.get("/models")
def models() -> dict[str, Any]:
    """Engine registry — what this deployment can actually run right now."""
    base_engines = [
        EngineStatus(
            name=name,
            available=True,
            detail="pitch track, summary, vibrato detection",
        )
        for name in available_engines()
    ]
    gateway = get_model_gateway()
    providers = [p.to_dict() for p in gateway.list_providers()]
    adapters = capabilities_as_dicts()
    base = ModelsResponse(backend_version=config.VERSION, engines=base_engines)
    return {
        **base.model_dump(),
        "providers": providers,
        "adapters": adapters,
    }

