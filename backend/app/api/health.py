"""Health and model-registry endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from engines.acoustic.pitch import available_engines
from .. import config
from ..schemas import EngineStatus, Health, ModelsResponse

router = APIRouter()


@router.get("/health", response_model=Health)
def health() -> Health:
    return Health(version=config.VERSION, engines=available_engines())


@router.get("/models", response_model=ModelsResponse)
def models() -> ModelsResponse:
    """Engine registry — what this deployment can actually run right now."""
    engines = [
        EngineStatus(
            name=name,
            available=True,
            detail="pitch track, summary, vibrato detection",
        )
        for name in available_engines()
    ]
    return ModelsResponse(backend_version=config.VERSION, engines=engines)
