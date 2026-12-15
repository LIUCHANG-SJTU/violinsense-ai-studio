"""Benchmark V2 评价器坐标测试(P0.2)。

锁定: DP/DTW 对照臂必须返回真实 onset_beats(而非音符索引) —
全八分音符与不等间距乐面下, 顺序正确跟随的拍位误差必须为 0。
(≤2e4cb63 的 DP/DTW 行以索引充拍位, 该口径数据不得再引用。)
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "benchmarks"))

from align_benchmark_v2 import (  # noqa: E402
    OnlineDP,
    OnlineDTWStd,
    _score_targets,
    sc_normal,
)


def _eighths():
    """全八分音符乐面: 索引 k 的真实拍位是 0.5k — 索引充拍位必被抓出。"""
    return [(i * 0.5, 60 + i, 0.5) for i in range(12)]


def _uneven():
    """不等间距乐面(附点/休止): 索引与拍位完全脱钩。"""
    return [(0.0, 60, 1.0), (1.5, 62, 0.5), (2.25, 64, 1.5),
            (4.0, 67, 1.0), (5.0, 69, 2.0), (7.5, 71, 0.5)]


class _ZeroRng:
    @staticmethod
    def uniform(a, b):
        return 0.0


@pytest.mark.parametrize("notes", [_eighths(), _uneven()],
                         ids=["all_eighths", "uneven_spacing"])
def test_dp_dtw_report_real_onsets(notes):
    targets = _score_targets(notes)
    ev, tr, _tp, _st = sc_normal(notes, _ZeroRng())
    for arm_cls in (OnlineDP, OnlineDTWStd):
        f = arm_cls(targets)
        errs = []
        for k, (t, midi) in enumerate(ev):
            out = f.step(t, midi)
            errs.append(abs(float(out.onset_beats) - tr[k]))
        assert max(errs) <= 0.1, (
            f"{arm_cls.__name__} 拍位误差 {max(errs):.3f} — "
            "疑似仍以音符索引充当 onset_beats")


def test_event_alignment_uses_matched_onset_not_transport():
    """finished/transport 的谱尾结束拍位不得混入事件对齐误差(P0.2):
    末事件 score_beats = 末音 onset(精确值); transport 钳制在谱尾结束拍位
    (onset+dur) — 两者显式区分, 各有严格预期值(P0-C: 杜绝空断言)。"""
    from engines.score_following.align_v2 import BeamSearchFollower

    notes = _uneven()
    targets = _score_targets(notes)
    ev, tr, _tp, _st = sc_normal(notes, _ZeroRng())
    f = BeamSearchFollower(targets)
    for k, (t, midi) in enumerate(ev):
        out = f.step(t, midi)
        assert abs(float(out.score_beats) - tr[k]) <= 0.1, f"event {k}"
    # 末事件: matched = 末音 onset(精确); transport = 谱尾结束拍位(精确钳制)
    last = targets[-1]
    assert float(out.score_beats) == last.onset_beats
    assert out.state == "finished"
    assert out.estimated_beats == last.onset_beats + last.duration_beats
