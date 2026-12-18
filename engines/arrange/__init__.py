"""ViolinSense-Arrange: 智能编配引擎(V1.0 工作流 H + R5 VS-Arrange)
/ Intelligent arrangement engine.

EN: Constraint-driven cross-instrument arrangement. V1.0 H ships three
    deterministic single-objective solver baselines (greedy / DP / beam) over a
    shared fingering cost model; R5 VS-Arrange adds the multi-objective
    constraint engine (engines/arrange/multi_objective.py), Pareto candidate
    output, and editable-score exports (engines/arrange/export.py).
    The original H API is untouched — additions only.

ZH: 约束驱动的跨乐器智能编配。V1.0 H 提供三种确定性单目标求解基线
    (greedy / DP / beam), 共享同一指法成本模型; R5 VS-Arrange 增加多目标
    约束引擎(multi_objective.py)、Pareto 候选输出与可编辑乐谱导出
    (export.py)。既有 H API 保持不变 — 只增不改。
"""
from .arranger import (
    ArrangeResult,
    arrange_beam,
    arrange_dp,
    arrange_greedy,
    arrange_notes,
)
from .export import (
    GM_PROGRAMS,
    midi_bytes,
    musicxml_str,
    pareto_to_musicir,
    to_musicir,
)
from .instruments import INSTRUMENTS, FROZEN_WEIGHTS, build_candidates, get_spec
from .multi_objective import (
    ARRANGEMENT_VERSION,
    DIRECTIONS,
    ENGINE_ID as MO_ENGINE_ID,
    MOArrangeResult,
    ParetoResult,
    SOLVERS,
    ArrangeWeights,
    WEIGHT_PROFILES,
    arrange_multi_objective,
    arrange_pareto,
)

__all__ = [
    # V1.0 H 基线(不动) / original H baselines (untouched)
    "ArrangeResult",
    "arrange_beam",
    "arrange_dp",
    "arrange_greedy",
    "arrange_notes",
    "INSTRUMENTS",
    "FROZEN_WEIGHTS",
    "build_candidates",
    "get_spec",
    # R5 VS-Arrange 多目标扩展 / R5 VS-Arrange multi-objective additions
    "MO_ENGINE_ID",
    "ARRANGEMENT_VERSION",
    "ArrangeWeights",
    "WEIGHT_PROFILES",
    "SOLVERS",
    "DIRECTIONS",
    "MOArrangeResult",
    "ParetoResult",
    "arrange_multi_objective",
    "arrange_pareto",
    "GM_PROGRAMS",
    "to_musicir",
    "pareto_to_musicir",
    "midi_bytes",
    "musicxml_str",
]
