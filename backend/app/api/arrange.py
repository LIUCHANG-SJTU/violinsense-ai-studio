"""Intelligent arrangement endpoint (V1.0 workflow H).

POST /api/v1/arrange
    {"notes": [{"midi": int 0..127, "onset_beats": float >= 0,
                "dur_beats": float > 0}, ...],
     "target": "violin" | "piano" | "guitar",
     "method": "greedy" | "dp" | "beam",      # 默认 dp / default dp
     "beam":   int 2..32}                     # 仅 method=beam 使用 / only for beam

EN: Thin HTTP mirror of engines/arrange/arranger.py. No state, no I/O, no
    queue: the whole computation is deterministic pure-numpy. Unplayable notes
    are never dropped — they come back with unplayable=true and a machine
    readable reason (see instruments.audit_group). This router is validated by
    backend/tests/test_arrange.py against an INDEPENDENT FastAPI app
    (include_router only, main.py untouched), per task contract.
    Limits: <= 500 notes per request (CPU-light solver, bounded latency);
    beam accepted for any method but only consumed by method="beam".

ZH: engines/arrange/arranger.py 的薄 HTTP 镜像。无状态、无 I/O、无队列:
    全部计算为确定性纯 numpy。不可演奏音符绝不丢弃 — 以 unplayable=true
    加机器可读原因返回(见 instruments.audit_group)。按任务契约, 本路由由
    backend/tests/test_arrange.py 用独立 FastAPI app(include_router,
    不挂载 main.py)自验。限制: 每请求 <= 500 音符(求解器为轻量 CPU,
    延迟有界); beam 对任意 method 都接受, 但仅 method=beam 消费。
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from engines.arrange.arranger import ENGINE_ID, arrange_notes

router = APIRouter(prefix="/arrange", tags=["arrange"])

MAX_NOTES = 500  # 求解器 O(N*K^2), 500 音符延迟有界 / O(N*K^2) solver, bounded latency


class ArrangeNoteIn(BaseModel):
    """单音符入参(MusicIR 扁平事件的最小子集) / One note (minimal MusicIR event subset)."""

    midi: int = Field(ge=0, le=127, description="MIDI 音高 0..127")
    onset_beats: float = Field(ge=0.0, le=1e6, description="起始拍")
    dur_beats: float = Field(gt=0.0, le=1e6, description="时长(拍), 必须 > 0")


class ArrangeRequest(BaseModel):
    """编配请求体 / Arrangement request body."""

    notes: list[ArrangeNoteIn] = Field(
        min_length=1, max_length=MAX_NOTES, description="音符序列(1..500)")
    target: Literal["violin", "piano", "guitar"]
    method: Literal["greedy", "dp", "beam"] = "dp"
    beam: int = Field(default=4, ge=2, le=32, description="beam 宽度(仅 method=beam)")


@router.post("")
def arrange(req: ArrangeRequest) -> dict:
    """编配主入口; 校验失败由 pydantic → 422 / Main entry; validation errors → 422."""
    result = arrange_notes(
        [n.model_dump() for n in req.notes],
        req.target,
        req.method,
        req.beam,
    )
    payload = result.to_dict()
    payload["request"] = {
        "n_notes_in": len(req.notes),
        "method": req.method,
        "beam": req.beam,
        "max_notes": MAX_NOTES,
    }
    payload["engine"] = ENGINE_ID
    return payload
