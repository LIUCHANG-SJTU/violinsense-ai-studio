"""API schemas. Mirrors web/src/data/types.ts so the existing frontend
can consume backend responses without changes."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

RecordingType = Literal["single_note", "open_string", "scale", "phrase"]


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    engines: list[str]


class EngineStatus(BaseModel):
    name: str
    available: bool
    detail: str = ""


class ModelsResponse(BaseModel):
    backend_version: str
    engines: list[EngineStatus]


class AnalysisSummary(BaseModel):
    mean_f0_hz: Optional[float] = None
    median_f0_hz: Optional[float] = None
    std_f0_hz: Optional[float] = None
    mean_cents_error: Optional[float] = None
    median_cents_error: Optional[float] = None
    voiced_ratio: float
    stable_frames_ratio: float


class PitchPoint(BaseModel):
    time: float
    f0: Optional[float] = None   # null = unvoiced
    cents: Optional[float] = None


class Feedback(BaseModel):
    en: str
    zh: str
    band: Literal["excellent", "good", "developing", "needs_work", "no_pitch"]


class AnalysisSource(BaseModel):
    source_name: str
    source_url: str
    license: str
    attribution: str
    can_show_publicly: bool


class VibratoInfo(BaseModel):
    detected: bool = False
    rate_hz: Optional[float] = None
    extent_cents: Optional[float] = None


class AnalysisMeta(BaseModel):
    """Backend extras beyond the frontend contract (additive, optional)."""

    engine: str
    n_frames: int
    n_voiced: int
    sample_rate: int
    target_a4_hz: float
    vibrato: VibratoInfo = VibratoInfo()


class Analysis(BaseModel):
    sample_id: str
    title: str
    engine: str
    recording_type: RecordingType
    target_note: str
    target_frequency_hz: float
    duration_sec: float
    summary: AnalysisSummary
    pitch_curve: list[PitchPoint]
    feedback: Feedback
    source: AnalysisSource
    meta: AnalysisMeta


class AnalysisAccepted(BaseModel):
    analysis_id: str
    analysis: Analysis


class ErrorResponse(BaseModel):
    detail: str
