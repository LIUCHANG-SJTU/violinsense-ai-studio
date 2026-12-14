"""优化器确定性回归测试(评审 §二.1/2.2 反例锁定)。

上一版缺陷(外部执行实证): ① 输入排列改变结果(first-match break);
② 去重后的音符无决策记录。本文件永久锁定这两项修复。
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from engines.transcribe import NoteCandidate, structured_optimize  # noqa: E402


def _candidate_trio():
    """评审原版反例: 三个同区间音符, 强度代理不同。"""
    return [NoteCandidate(60, 0.0, 1.0, 0.5),
            NoteCandidate(72, 0.0, 1.0, 0.4),
            NoteCandidate(84, 0.0, 1.0, 0.9)]


def test_permutation_invariance():
    """任意输入排列必须产生完全相同的保留集合(评审 §二.1 反例)。"""
    base = _candidate_trio()
    ref_kept, _ = structured_optimize(base)
    ref_set = {(e.pitch, round(e.onset, 3), round(e.offset, 3)) for e in ref_kept}
    for perm in itertools.permutations(base):
        kept, _ = structured_optimize(list(perm))
        kept_set = {(e.pitch, round(e.onset, 3), round(e.offset, 3)) for e in kept}
        assert kept_set == ref_set, (
            f"permutation changed result: {sorted(kept_set)} != {sorted(ref_set)}"
        )


def test_decision_completeness_with_duplicates():
    """重复音符对: 两个输入事件都必须有决策; 被去重者有明确拒绝原因。"""
    events = [NoteCandidate(69, 0.0, 1.0, 0.9, note_id=""),
              NoteCandidate(69, 0.02, 1.0, 0.4, note_id="")]
    # 空 note_id → with_stable_ids 在 structured_optimize 内部补发
    kept, decisions = structured_optimize(events)
    assert len(decisions) == 2, "every input event must have exactly one decision"
    kept_reasons = [d for d in decisions if d.kept]
    dropped = [d for d in decisions if not d.kept]
    assert len(kept_reasons) == 1 and len(dropped) == 1
    assert "duplicate" in dropped[0].reason
    assert len(kept) == 1


def test_input_not_mutated():
    """原始候选不得被原地修改(评审 §二.2)。"""
    events = [NoteCandidate(60, 0.0, 1.0, 0.5),
              NoteCandidate(72, 0.0, 1.0, 0.4)]
    before = [(e.pitch, e.onset, e.offset, e.confidence) for e in events]
    structured_optimize(events)
    after = [(e.pitch, e.onset, e.offset, e.confidence) for e in events]
    assert before == after


def test_fast_repeats_not_merged():
    """同一音高快速重复演奏(起音间隔 ≥ 50ms)不得被去重吞掉。"""
    events = [NoteCandidate(60, 0.00, 0.30, 0.8),
              NoteCandidate(60, 0.35, 0.65, 0.8)]  # 起音间隔 0.35s >> 50ms
    kept, decisions = structured_optimize(events)
    assert len(kept) == 2 and len(decisions) == 2
    assert all(d.kept for d in decisions)


def test_true_octave_pair_both_survive():
    """真实八度和弦(C4+C5, 独立起音/时值/振幅)必须双双保留。"""
    events = [NoteCandidate(60, 0.00, 1.2, 0.8),
              NoteCandidate(72, 0.02, 1.3, 0.75)]
    kept, decisions = structured_optimize(events)
    pitches = sorted(e.pitch for e in kept)
    assert pitches == [60, 72]
    assert all(d.kept for d in decisions)


def test_stable_ids_deterministic():
    """note_id 按输入顺序分配且确定性(相同输入 → 相同 ID 集合)。"""
    base = _candidate_trio()
    _, d1 = structured_optimize(base)
    ids1 = {d.note_id for d in d1}
    for _ in range(3):
        _, d2 = structured_optimize(_candidate_trio())
        assert {d.note_id for d in d2} == ids1
