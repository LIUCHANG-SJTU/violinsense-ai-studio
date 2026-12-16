"""Expression analysis endpoint (V0.6 C1 Performance Intelligence base).

EN: POST /api/v1/expression/analyze — per-note F0 series in, pitch center /
    vibrato / glide analysis out (pure numpy engine, stateless; nothing is
    persisted). Input validation: non-empty, finite, positive f0; equal-length
    strictly-increasing times; positive ref_hz. Violations → 422.
ZH: 表现力分析端点(V0.6 C1 基础)。POST /api/v1/expression/analyze — 输入单音
    F0 序列, 输出音准中心/揉弦/滑音分析(纯 numpy 引擎, 无状态, 不落盘)。
    输入校验: f0 非空/有限/正数, times 等长且严格递增, ref_hz 为正; 违规返回
    422。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from engines.expression.pitch_center import analyze_note_pitch_series

router = APIRouter(prefix="/expression", tags=["expression"])

# DoS bound: ~55 min of 60 Hz frame-rate pitch series in one request.
# 请求体上限: 单请求最多 20 万帧(约 60Hz 帧率 × 55 分钟), 防滥用。
MAX_SERIES_LEN = 200_000


class ExpressionAnalyzeRequest(BaseModel):
    """Request body for per-note expression analysis.

    EN: Pydantic enforces structure (list[float], min length, ref_hz > 0);
        semantic finiteness/positivity checks happen in the engine and are
        mapped to HTTP 422 below.
    ZH: 结构校验(list[float]、最小长度、ref_hz>0)由 Pydantic 承担; 有限性/
        正数等语义校验在引擎内完成, 端点层统一映射为 HTTP 422。
    """

    f0_hz: list[float] = Field(
        ...,
        min_length=1,
        description="Frame-level F0 values in Hz (positive, finite).",
        examples=[[261.6, 261.8, 262.1]],
    )
    times: list[float] = Field(
        ...,
        min_length=1,
        description="Frame timestamps in seconds (finite, strictly increasing).",
        examples=[[0.0, 0.005, 0.01]],
    )
    ref_hz: float = Field(
        default=261.63,
        gt=0,
        description="Reference frequency in Hz (default: C4 = 261.63).",
    )


class ExpressionAnalysis(BaseModel):
    """Response schema — exact mirror of the engine's result dict.

    ZH: 响应模型 — 与 engines/expression/pitch_center.py 的结果 dict 严格镜像。
    """

    engine: str
    n_frames: int
    n_steady_frames: int
    steady_start_sec: float | None = None
    steady_end_sec: float | None = None
    cents_series: list[float]
    steady_cents: list[float]
    pitch_center_cents: float | None = None
    pitch_center_hz: float | None = None
    cents_rms: float | None = None
    cents_rms_about_center: float | None = None
    vibrato_detected: bool
    vibrato_rate_hz: float | None = None
    vibrato_extent_cents: float | None = None
    vibrato_peak_dominance: float
    glide_detected: bool
    glide_direction: str | None = None
    glide_net_cents: float | None = None
    notes: list[str] = []


@router.post("/analyze", response_model=ExpressionAnalysis)
def analyze_expression(payload: ExpressionAnalyzeRequest) -> ExpressionAnalysis:
    """Analyze one note's F0 series (pitch center / vibrato / glide).

    ZH: 单音表现力分析端点; 校验失败一律 422 并给出明确原因。
    """
    if len(payload.f0_hz) > MAX_SERIES_LEN or len(payload.times) > MAX_SERIES_LEN:
        raise HTTPException(
            status_code=413,
            detail=f"series too long (max {MAX_SERIES_LEN} frames per request)",
        )
    try:
        result = analyze_note_pitch_series(payload.f0_hz, payload.times, payload.ref_hz)
    except ValueError as exc:
        # Engine-side semantic validation is the single source of truth for
        # domain constraints; surface it verbatim as an unprocessable entity.
        # 引擎侧语义校验是领域约束的唯一权威; 原样透传为 422。
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ExpressionAnalysis(**result)
