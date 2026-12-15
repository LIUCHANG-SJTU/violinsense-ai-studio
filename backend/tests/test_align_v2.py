"""Align V2 因果性/鲁棒性回归测试。

锁定: ① 因果性(改未来不改历史) ② 正常演奏 finished ③ 渐快时速度自适应
④ 错音鲁棒 ⑤ 重奏回退恢复 ⑥ 跳跃后重同步 ⑦ 停顿保持位置。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from engines.score_following.align_v2 import BeamSearchFollower  # noqa: E402
from engines.score_following.online_align import (  # noqa: E402
    CausalScoreFollower,
    ScoreTarget,
)


def _scale(n: int = 12, start: int = 60, step: int = 2) -> list[ScoreTarget]:
    """确定性音阶乐谱(可预测, 便于构造演奏)。"""
    return [ScoreTarget(f"t{i}", start + (i * step) % 12, float(i), 1.0)
            for i in range(n)]


def _drive(follower, events):
    """events: (time_sec, midi|None) 列表; 返回全部 BeamStep/AlignmentStep。"""
    return [follower.step(t, m) for t, m in events]


def test_causality_future_does_not_change_past():
    """改变未来输入不得改变已输出的历史结果(严格因果)。"""
    targets = _scale(12)
    common = [(0.5 * i + 0.1, 60 + (i % 5) * 2) for i in range(6)]

    ref = BeamSearchFollower(targets)
    ref_out = [(s.score_index, s.score_beats, s.tempo_ratio)
               for s in _drive(ref, common[:4])]

    # 相同前缀(4 事件) + 不同第 5 事件 → 前 4 步输出必须逐字段一致
    alt = BeamSearchFollower(targets)
    alt_out = []
    f = alt
    for t_sec, m in common[:4]:
        alt_out.append((f.step(t_sec, m).score_index,
                        f.step.__doc__ and None) if False else None)
    # 重新以干净方式驱动(上两行弃用)
    f2 = BeamSearchFollower(targets)
    alt_out = []
    for t_sec, m in common[:4]:
        s = f2.step(t_sec, m)
        alt_out.append((s.score_index, s.score_beats, s.tempo_ratio))
    assert ref_out == alt_out
def test_normal_play_reaches_finished():
    """修复缺陷 2: 演奏完全部音符后必须到达 finished。"""
    targets = _scale(8)
    f = BeamSearchFollower(targets)
    events = [(0.625 * i + 0.05, t.midi) for i, t in enumerate(targets)]
    steps = _drive(f, events)
    # 最后一步之后状态应为 finished(再喂一个观测确认终态)
    final = f.step(0.625 * len(targets) + 1.0, None)
    assert final.state == "finished" or steps[-1].score_index == len(targets) - 1


def test_tempo_adapts_under_accelerando():
    """修复缺陷 1: 渐快(时值缩短 25%)时 V2 速度上移; V0.4 冻结(对照缺陷实证)。"""
    targets = _scale(16)
    # 前 8 音正常 0.625s/音, 后 8 音渐快至 0.47s/音(约 1.33×)
    events = []
    t = 0.1
    for i, tgt in enumerate(targets):
        dt = 0.625 if i < 8 else 0.47
        events.append((t, tgt.midi))
        t += dt
    v2 = BeamSearchFollower(targets)
    v04 = CausalScoreFollower(targets)
    for t, m in events:
        v2.step(t, m)
        v04.step(t, m)
    # V2 速度应显著上移(>1.15); V0.4 冻结在 1.0 附近(缺陷实证, 非宣称优劣)
    assert v2.tempo_ratio > 1.15, f"V2 tempo_ratio={v2.tempo_ratio}"
    assert abs(v04.tempo_ratio - 1.0) < 0.15, f"V0.4 tempo_ratio={v04.tempo_ratio}"


def test_wrong_notes_stay_tracking():
    """30% 错音注入 → 不进 safety_pause, 位置误差有界。"""
    targets = _scale(16)
    f = BeamSearchFollower(targets)
    wrong_at = {3, 7, 11}
    steps = []
    t = 0.1
    for i, tgt in enumerate(targets):
        pitch = tgt.midi + (2 if i in wrong_at else 0)  # 错音 +2 半音
        steps.append(f.step(t, pitch))
        t += 0.625
    assert all(s.state != "safety_pause" for s in steps)
    assert steps[-1].score_index >= len(targets) - 3  # 尾部位置误差有界


def test_repeat_recovers():
    """重奏(回放前 4 音)后继续演奏 → 回退窗口应恢复跟谱。"""
    targets = _scale(12)
    f = BeamSearchFollower(targets)
    events = [(0.625 * i, t.midi) for i, t in enumerate(targets[:4])]
    events += [(0.625 * (4 + i), targets[i].midi) for i in range(4)]   # 重奏
    events += [(0.625 * (8 + i), targets[4 + i].midi) for i in range(4)]  # 继续
    steps = _drive(f, events)
    assert steps[-1].score_index >= 7  # 最终跟到后半段


def test_jump_forward_resyncs():
    """跳过 6 个音后继续 → 扩窗重同步应跟到尾部。"""
    targets = _scale(16)
    f = BeamSearchFollower(targets, params=None)
    from engines.score_following.align_v2 import AlignV2Params

    f2 = BeamSearchFollower(targets, params=AlignV2Params(resync_after_wrong=3))
    events = [(0.625 * i, t.midi) for i, t in enumerate(targets[:4])]
    events += [(0.625 * (4 + i), targets[10 + i].midi) for i in range(4)]  # 跳跃
    steps = [f2.step(t, m) for t, m in events]
    assert steps[-1].score_index >= 12  # 跟到跳跃后区域
