"""AI Maestro coaching API — evidence-grounded tutoring via Model Gateway."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from model_gateway.gateway import get_model_gateway

router = APIRouter(prefix="/maestro", tags=["maestro"])


class MaestroFeedbackRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    instrument: Literal["violin", "piano", "guitar"] = "violin"
    language: Literal["en", "zh"] = "en"
    preferred_provider: str = "auto"
    evidence: dict[str, Any] = Field(default_factory=dict)


@router.post("/feedback")
def maestro_feedback(req: MaestroFeedbackRequest) -> dict[str, Any]:
    gateway = get_model_gateway()
    return gateway.evidence_grounded_coach(
        evidence=req.evidence,
        question=req.question,
        instrument=req.instrument,
        language=req.language,
        preferred_provider=req.preferred_provider,
    )
