"""ViolinSense-Arrange: 智能编配引擎(V1.0 工作流 H) / Intelligent arrangement engine.

EN: Constraint-driven cross-instrument arrangement with three deterministic
    solver baselines (greedy / DP / beam) over a shared fingering cost model.
ZH: 约束驱动的跨乐器智能编配, 三种确定性求解基线(greedy / DP / beam)
    共享同一指法成本模型。
"""
from .arranger import (
    ArrangeResult,
    arrange_beam,
    arrange_dp,
    arrange_greedy,
    arrange_notes,
)
from .instruments import INSTRUMENTS, FROZEN_WEIGHTS, build_candidates, get_spec

__all__ = [
    "ArrangeResult",
    "arrange_beam",
    "arrange_dp",
    "arrange_greedy",
    "arrange_notes",
    "INSTRUMENTS",
    "FROZEN_WEIGHTS",
    "build_candidates",
    "get_spec",
]
