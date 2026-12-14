"""ViolinSense-Transcribe — 结构化音符优化器与对比管线。"""
from engines.transcribe.optimizer import (  # noqa: F401
    NoteCandidate,
    NoteDecision,
    OptimizerParams,
    PIPELINES,
    structured_optimize,
    with_stable_ids,
)
