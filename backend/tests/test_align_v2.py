"""Align V2 回归测试(V2.1 正确性优先轮)。

锁定: ① 严格因果(改未来不改历史) ② 演奏完成→finished ③ 渐快速度自适应
④ 错音鲁棒 ⑤ 重奏(回放)恢复 ⑥ 跳跃后重同步 ⑦ 常速 96/96、96/150、96/60
速度 EMA 收敛 ⑧ 重奏/跳跃不污染速度(评审回归要求) ⑨ 空乐谱拒绝。
EN: strict causality, finished state, tempo adaptation, wrong-note
robustness, repeat recovery, jump resync, constant-rate EMA convergence
(96/96, 96/150, 96/60 BPM), tempo non-pollution under repeat/jump,
empty-score rejection.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from engines.score_following.align_v2 import (  # noqa: E402
    AlignV2Params,
    BeamSearchFollower,
)
from engines.score_following.online_align import (  # noqa: E402
    CausalScoreFollower,
    ScoreTarget,
)


def _scale(n: int = 16, start: int = 60, step: int = 3) -> list[ScoreTarget]:
    """全唯一音高乐谱(无 %12 回绕 — 重复音高歧义是 v1 已知限制, 测试不引入)。

    step=3 保证错音 +2 半音不会与任何目标音高碰撞(3k ≡ 2 mod 12 无解)。
    """
    return [ScoreTarget(f"t{i}", start + i * step, float(i), 1.0)
            for i in range(n)]


def _drive(follower, events):
    """events: (time_sec, midi|None) 列表; 逐事件因果驱动。"""
    return [follower.step(t, m) for t, m in events]


# ---------------------------------------------------------------------------
# ① 因果性: 相同前缀 + 不同未来 → 历史输出逐字段一致
# ---------------------------------------------------------------------------

def test_causality_future_does_not_change_past():
    targets = _scale(12)
    prefix = [(0.5 * i + 0.1, targets[i].midi) for i in range(4)]
    suffix_a = [(2.2, targets[4].midi), (2.7, targets[5].midi)]
    suffix_b = [(2.2, None), (2.7, targets[5].midi + 5)]   # 未来分支不同

    a_out = [(s.score_index, s.score_beats, s.tempo_ratio)
             for s in _drive(BeamSearchFollower(targets), prefix + suffix_a)]
    b_out = [(s.score_index, s.score_beats, s.tempo_ratio)
             for s in _drive(BeamSearchFollower(targets), prefix + suffix_b)]

    assert b_out[:4] == a_out[:4], "相同前缀的历史输出被未来分支改变"


# ---------------------------------------------------------------------------
# ② finished / ⑨ 空乐谱
# ---------------------------------------------------------------------------

def test_normal_play_reaches_finished():
    """修复缺陷 2: 演奏完全部音符后必须到达 finished(严格断言)。"""
    targets = _scale(8)
    f = BeamSearchFollower(targets)
    events = [(0.625 * i + 0.05, t.midi) for i, t in enumerate(targets)]
    _drive(f, events)
    final = f.step(0.625 * len(targets) + 1.0, None)
    assert final.state == "finished", f"tail state={final.state}"


def test_empty_score_rejected():
    with pytest.raises(ValueError):
        BeamSearchFollower([])


# ---------------------------------------------------------------------------
# ③ 速度: 渐快自适应 + 常速收敛(96/96, 96/150, 96/60)
# ---------------------------------------------------------------------------

def test_tempo_adapts_under_accelerando():
    """修复缺陷 1: 渐快(0.625→0.47 s/音)时 V2 速度上移; V0.4 冻结(缺陷实证)。"""
    targets = _scale(16)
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


@pytest.mark.parametrize("played_bpm,expected_ratio",
                         [(96, 1.0), (150, 150 / 96), (60, 60 / 96)],
                         ids=["96/96", "96/150", "96/60"])
def test_tempo_ema_converges_constant_rate(played_bpm, expected_ratio):
    """常速回归: 速度 EMA 须收敛到 真实BPM/名义BPM(96/96、96/150、96/60)。"""
    targets = _scale(16)
    f = BeamSearchFollower(targets, nominal_bpm=96.0)
    dt = 60.0 / played_bpm          # 150→0.4s, 96→0.625s, 60→1.0s
    t = 0.05
    for tgt in targets:
        f.step(t, tgt.midi)
        t += dt
    assert abs(f.tempo_ratio - expected_ratio) < 0.15, (
        f"bpm={played_bpm} tempo_ratio={f.tempo_ratio} "
        f"expected≈{expected_ratio:.3f}")


# ---------------------------------------------------------------------------
# ④ 错音鲁棒
# ---------------------------------------------------------------------------

def test_wrong_notes_stay_tracking():
    """错音注入(+2 半音, 与全部目标音不同余)→ 不进 safety_pause, 位置到末音。"""
    targets = _scale(16)
    f = BeamSearchFollower(targets)
    wrong_at = {3, 7, 11}
    steps = []
    t = 0.1
    for i, tgt in enumerate(targets):
        pitch = tgt.midi + (2 if i in wrong_at else 0)
        steps.append(f.step(t, pitch))
        t += 0.625
    assert all(s.state != "safety_pause" for s in steps)
    assert steps[-1].score_index == len(targets) - 1


# ---------------------------------------------------------------------------
# ⑤ 重奏恢复 / ⑥ 跳跃重同步
# ---------------------------------------------------------------------------

def test_repeat_recovers():
    """重奏: 演奏 0-7 → 回放 4-7 → 继续 8-11; 回退窗口应恢复并跟到末音。"""
    targets = _scale(12)
    f = BeamSearchFollower(targets)
    t = 0.05
    steps = []
    for i in list(range(8)) + list(range(4, 8)) + list(range(8, 12)):
        steps.append(f.step(t, targets[i].midi))
        t += 0.625
    assert steps[-1].score_index == 11, f"final idx={steps[-1].score_index}"


def test_jump_forward_resyncs():
    """跳过 6 个音后继续 → 扩窗重同步(resync_after_wrong=3)应跟到末音。"""
    targets = _scale(16)
    f2 = BeamSearchFollower(targets, params=AlignV2Params(resync_after_wrong=3))
    t = 0.05
    steps = []
    for i in list(range(4)) + list(range(10, 16)):
        steps.append(f2.step(t, targets[i].midi))
        t += 0.625
    assert steps[-1].score_index == 15, f"final idx={steps[-1].score_index}"


# ---------------------------------------------------------------------------
# ⑦/⑧ 重奏与跳跃不污染速度(评审回归要求)
# ---------------------------------------------------------------------------

def test_repeat_and_jump_do_not_pollute_tempo():
    """演奏 0-7 → 回放 4-7 → 跳到 10-15: 全程常速, 速度 EMA 必须保持 1.0。"""
    targets = _scale(16)
    f = BeamSearchFollower(targets)
    t = 0.05
    for i in list(range(8)) + list(range(4, 8)) + list(range(10, 16)):
        f.step(t, targets[i].midi)
        t += 0.625
    # 回退(jump<0)与结构性跳跃(d_beats>1.5)均被排除出速度样本
    assert abs(f.tempo_ratio - 1.0) < 0.05, f"tempo polluted: {f.tempo_ratio}"
