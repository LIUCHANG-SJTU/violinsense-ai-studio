"""Verifiable ABRSM Practical Grade Exam Scoring Model (V0.4).

EN: Strict arithmetic mirror of official ABRSM Practical Grade marking structure:
    Piece A (0..30) + Piece B (0..30) + Piece C (0..30)
  + Scales & Arpeggios (0..21) + Sight-Reading (0..21) + Aural (0..18) = 150 total.
  Pass >= 100, Merit >= 120, Distinction >= 130.
  Never fabricates scores when component inputs are missing (None).
ZH: 严格对齐 ABRSM 实用考级官方 150 分结构（三首乐曲各 30 分 + 音阶琶音 21 分 + 视奏 21 分 + 听力 18 分），
保证总分严格等于分项之和，并在缺失实测数据时拒绝生成虚假满分或优秀等级。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

ABRSM_COMPONENT_MAX: dict[str, int] = {
    "piece_a": 30,
    "piece_b": 30,
    "piece_c": 30,
    "scales_arpeggios": 21,
    "sight_reading": 21,
    "aural": 18,
}
ABRSM_TOTAL_MAX = sum(ABRSM_COMPONENT_MAX.values())  # 150


@dataclass(frozen=True)
class ExamRubricResult:
    components: dict[str, Optional[int]]
    completed_components: int
    total_components: int
    scored_points: int
    possible_points: int
    is_complete: bool
    band: str  # incomplete | developing | pass | merit | distinction
    disclaimer_en: str
    disclaimer_zh: str


def evaluate_abrsm_practice(components: dict[str, Optional[int]]) -> ExamRubricResult:
    """Compute exact sum of provided ABRSM components with strict bounds validation."""
    cleaned: dict[str, Optional[int]] = {}
    scored = 0
    possible = 0
    completed = 0

    for key, max_val in ABRSM_COMPONENT_MAX.items():
        raw = components.get(key)
        if raw is None:
            cleaned[key] = None
            continue
        val = int(raw)
        if val < 0 or val > max_val:
            raise ValueError(f"Component '{key}' score {val} out of valid range 0..{max_val}")
        cleaned[key] = val
        scored += val
        possible += max_val
        completed += 1

    is_complete = completed == len(ABRSM_COMPONENT_MAX)
    if not is_complete:
        band = "incomplete"
    elif scored >= 130:
        band = "distinction"
    elif scored >= 120:
        band = "merit"
    elif scored >= 100:
        band = "pass"
    else:
        band = "developing"

    return ExamRubricResult(
        components=cleaned,
        completed_components=completed,
        total_components=len(ABRSM_COMPONENT_MAX),
        scored_points=scored,
        possible_points=possible,
        is_complete=is_complete,
        band=band,
        disclaimer_en="Platform practice self-assessment following ABRSM 150-mark structure; NOT an official ABRSM examination result.",
        disclaimer_zh="基于 ABRSM 150 分结构的平台自测评估，非官方考级成绩。",
    )
