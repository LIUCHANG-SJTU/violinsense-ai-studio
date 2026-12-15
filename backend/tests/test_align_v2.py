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
    # 回退(jump<0)与结构性跳跃(隐含比出带)均被排除出速度样本
    assert abs(f.tempo_ratio - 1.0) < 0.05, f"tempo polluted: {f.tempo_ratio}"


# ---------------------------------------------------------------------------
# V2.2 / Task 2 边界回归(评审七点)
# ---------------------------------------------------------------------------

def test_pause_freezes_position_estimate():
    """评审 Task 2-1: paused 状态连续估计必须冻结在锚点(伴奏不得超前)。
    注: 全曲奏完后的静默 = finished(终态语义), 停顿须在曲中触发。"""
    targets = _scale(8)
    f = BeamSearchFollower(targets)
    t = 0.1
    for tgt in targets[:5]:            # 奏到 idx 4(锚点拍位 4.0), 曲中停顿
        f.step(t, tgt.midi)
        t += 0.625
    ests = []
    for k in range(1, 5):              # 2.2s 停顿内的显式静默观测
        s = f.step(t + k * 0.55, None)
        ests.append(s.estimated_beats)
        assert s.state == "paused"
    assert all(abs(e - 4.0) < 0.01 for e in ests), f"pause drift: {ests}"


def test_safety_pause_freezes_and_finished_clamps():
    """连续 4 次失配 → safety_pause 估计冻结; finished 估计钳制在谱尾。"""
    targets = _scale(8)
    f = BeamSearchFollower(targets)
    t = 0.1
    for tgt in targets[:4]:
        f.step(t, tgt.midi)
        t += 0.625
    s = None
    for _ in range(5):                 # 音高 100 不在乐面(60..81)→ 连续失配
        s = f.step(t, 100)
        t += 0.625
    assert s is not None and s.state == "safety_pause"
    assert abs(s.estimated_beats - 3.0) < 0.01, f"safety drift: {s.estimated_beats}"

    sc4 = _scale(4)
    f2 = BeamSearchFollower(sc4)
    t = 0.1
    for tgt in sc4:
        f2.step(t, tgt.midi)
        t += 0.625
    fin = f2.step(t + 1.0, None)
    assert fin.state == "finished"
    assert abs(fin.estimated_beats - 4.0) < 0.01   # 末音 onset 3 + 时值 1


def test_input_validation_rejects_bad_observations():
    """评审 Task 2-3: 非有限时间/时间倒退/越界音高 → ValueError。"""
    f = BeamSearchFollower(_scale(4))
    with pytest.raises(ValueError):
        f.step(float("nan"), 60)
    with pytest.raises(ValueError):
        f.step(float("inf"), 60)
    f2 = BeamSearchFollower(_scale(4))
    f2.step(1.0, 60)
    with pytest.raises(ValueError):
        f2.step(0.5, 63)               # 时间倒退
    with pytest.raises(ValueError):
        f2.step(1.5, -1)
    with pytest.raises(ValueError):
        f2.step(1.5, 128)


def test_before_first_match_position_is_score_start():
    """评审 Task 2-7: 未匹配任何音符时位置输出与乐谱起点一致。"""
    f = BeamSearchFollower(_scale(8))
    s = f.step(0.5, None)
    assert s.score_index == 0
    assert s.estimated_beats == 0.0
    s2 = f.step(1.0, 100)              # 未匹配音(合法域内, 不在乐面)
    assert s2.score_index == 0
    assert s2.estimated_beats == 0.0


def test_tempo_band_samples_long_notes_and_adapts():
    """评审 Task 2-5: 二分音符谱(onset 间距 2 beats)在节奏连续时照常采样 —
    渐快中速度须上移(旧 1.5 beat 硬窗会完全冻结长音采样, 此为回归对照)。"""
    targets = [ScoreTarget(f"t{i}", 60 + 3 * i, float(2 * i), 2.0)
               for i in range(8)]      # 乐谱 onset 间距 = 2 beats
    f = BeamSearchFollower(targets)
    t = 0.1
    for i, tgt in enumerate(targets):
        dt = 2.0 * 0.625 if i < 4 else 2.0 * 0.47   # 演奏同间距; 后半渐快
        f.step(t, tgt.midi)
        t += dt
    assert f.tempo_ratio > 1.15, f"long-note sampling frozen: {f.tempo_ratio}"


def test_dedup_keeps_same_position_different_tempo():
    """评审 Task 2-4: 同位置不同速度路径不得被无条件合并。"""
    from dataclasses import replace

    from engines.score_following.align_v2 import Hypothesis

    f = BeamSearchFollower(_scale(6))
    h1 = Hypothesis(score_index=2, last_matched_idx=1, tempo_ratio=1.0,
                    last_match_time=0.5, cum_cost=1.0,
                    consecutive_wrong=0, matched_beats=1.0)
    h2 = replace(h1, tempo_ratio=1.4, cum_cost=1.2)
    f.beam = [h1, h2]
    f.step(1.1, 66)                    # 匹配 idx2 → 同键不同速度后继都须存活
    buckets = {round(h.tempo_ratio, 2) for h in f.beam
               if h.score_index == 3 and h.last_matched_idx == 2}
    assert len(buckets) >= 2, f"tempo paths merged: {buckets}"


def test_beam_diagnostics_present():
    """评审 Task 2-8: 束间距与位置分布诊断字段存在且类型正确。"""
    f = BeamSearchFollower(_scale(8))
    s = f.step(0.5, 60)
    assert isinstance(s.beam_gap, float) and s.beam_gap >= 0.0
    assert isinstance(s.pos_spread, int) and s.pos_spread >= 0


# ---------------------------------------------------------------------------
# V2.2 自适应重定位行为锁定
# ---------------------------------------------------------------------------

def test_v22_long_jump_resyncs_without_param_tuning():
    """V2.2 核心: 默认参数下 6 音跳跃须重同步(V2.1 同参数下做不到 3.6 MAE)。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    targets = _scale(16)
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    steps = []
    for i in list(range(4)) + list(range(10, 16)):
        steps.append(f.step(t, targets[i].midi))
        t += 0.625
    # 重定位须落地: 末事件锚定真实位置(15), 且证据债已清(无未确认跳跃)
    assert steps[-1].score_index == 15, f"final idx={steps[-1].score_index}"
    assert f.beam[0].relo_debt == 0.0
    assert f.relo_spawns > 0


def test_v22_single_wrong_note_does_not_jump():
    """评审 V2.2 约束: 单个错音不得触发高置信度大幅跳跃。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    targets = _scale(12)
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    steps = []
    for i in range(6):
        pitch = targets[i].midi + (2 if i == 3 else 0)   # 仅第 4 音错
        steps.append(f.step(t, pitch))
        t += 0.625
    # 末位置必须仍在错音后的正确锚点(idx 5), 无远距跳跃
    assert steps[-1].score_index == 5, f"jumped on single wrong: {steps[-1].score_index}"
    assert abs(steps[-1].estimated_beats - 5.0) < 0.1


# ---------------------------------------------------------------------------
# P0.1 提交门控: committed 才能驱动伴奏
# ---------------------------------------------------------------------------

def test_committed_does_not_jump_on_insufficient_evidence():
    """重定位候选胜出但证据不足 → committed 不跳跃, pending=True。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    targets = _scale(16)
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    order = list(range(4)) + [10, 11, 12, 13]
    steps = []
    beams: list[list[tuple]] = []
    for i in order:
        steps.append(f.step(t, targets[i].midi))
        beams.append([(h.last_matched_idx, round(h.relo_debt, 1),
                       h.confirm_streak, round(h.cum_cost, 1)) for h in f.beam])
        t += 0.625
    # 核心契约: 候选存在时 committed 不得移动, epoch 不得递增
    assert steps[4].committed_index == 3, f"early commit: {steps[4].committed_index}"
    assert steps[5].committed_index == 3, f"early commit: {steps[5].committed_index}"
    assert steps[6].committed_index == 3
    assert steps[6].committed_epoch == 0
    assert steps[6].relocalization_pending is True, f"beams={beams}"
    # 束快照留证: 候选家族(anchor 11/12/13)的 spawn 时序与朴素推演
    # 不一致 — 开放问题(见汇报), committed 安全性不受影响


def test_commit_after_confirmation_threshold():
    """连续证据达门槛 → 正式提交新位置, epoch 递增。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    targets = _scale(16)
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    steps = []
    for i in list(range(4)) + list(range(10, 16)):
        steps.append(f.step(t, targets[i].midi))
        t += 0.625
    assert steps[-1].committed_index == 15, f"committed={steps[-1].committed_index}"
    assert steps[-1].committed_epoch >= 1
    assert steps[-1].relocalization_pending is False


def test_mismatch_during_confirmation_resets_progress():
    """确认过程中失配 → 确认进度归零: 对照无失配时提交提前一拍,
    插入失配后提交被推迟(可观测行为差异 — P0.1 连续确认语义)。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    targets = _scale(16)

    def _run(order):
        f = AdaptiveRelocFollower(targets)
        t = 0.05
        steps = []
        for i in order:
            midi = 100 if i == 100 else targets[i].midi   # 100 = 乐面外失配
            steps.append(f.step(t, midi))
            t += 0.625
        return steps

    base = _run([0, 1, 2, 3, 10, 11, 12, 13, 14, 15])
    disrupted = _run([0, 1, 2, 3, 10, 11, 12, 100, 13, 14, 15])
    # 基线: 连续确认在第 9 事件(末)攒满 → 提交; 插入失配 → 提交推迟
    assert base[9].committed_index == 15
    assert disrupted[9].committed_index == 3, (
        f"失配未重置进度: committed={disrupted[9].committed_index}")
    assert disrupted[9].relocalization_pending is True
    assert disrupted[10].committed_index == 15
    assert disrupted[10].committed_epoch >= 1


def test_normal_tracking_has_no_commit_delay():
    """正常局部跟踪: committed 与假设位置逐步同步, 无重定位延迟。"""
    targets = _scale(10)
    f = BeamSearchFollower(targets)
    t = 0.05
    steps = []
    for i in range(10):
        steps.append(f.step(t, targets[i].midi))
        t += 0.625
    for k, s in enumerate(steps):
        assert s.committed_index == k, f"step{k}: committed={s.committed_index}"
        assert s.relocalization_pending is False
    assert steps[-1].committed_epoch == 0


def test_pending_candidate_cannot_be_finished_or_full_confidence():
    """pending 候选禁止进入 finished / 输出 confidence=1(P0.1)。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    targets = _scale(12)
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    steps = []
    # 0-3 正常; 两个乐面外失配(触发重定位); 末音 11(仅 1 个确认事件 — 债未清)
    for i in [0, 1, 2, 3, 100, 100, 11]:
        midi = 100 if i == 100 else targets[i].midi
        steps.append(f.step(t, midi))
        t += 0.625
    last = steps[-1]
    # 生成步: 候选代价高于局部错音路径 → 不夺 best, 但必须参与推断(P0.1)
    assert any(h.last_matched_idx == 11 for h in f.beam), "候选未入束"
    assert last.relocalization_pending is True        # 证据不足
    assert last.state != "finished", f"pending 却 finished: {last.state}"
    assert last.confidence < 1.0
    assert last.committed_index == 3                  # committed 不动


# ---------------------------------------------------------------------------
# P0-C 重复旋律确认 + 回奏方向确认
# ---------------------------------------------------------------------------

def test_repeated_melody_relo_confirmation_safety():
    """重复旋律: 周期动机下"跳到 idx8"与"继续 idx4"音高完全相同 —
    唯一可严格断言的安全性质: committed 只落在与已奏音高一致的相位
    (锚点+1 ≡ 动机边界), 绝不落在音高不一致位置(P0-C); 相位歧义
    本身是 P3 rhythm-context 的研究课题, 此处不假装可消歧。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    from engines.score_following.align_v22 import AdaptiveRelocFollower

    motif = [60, 62, 64, 65]
    targets = [ScoreTarget(f"t{i}", motif[i % 4], float(i), 1.0)
               for i in range(16)]
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    steps = []
    order = list(range(4)) + [8, 9, 10, 11, 12, 13]
    for k, i in enumerate(order):
        steps.append(f.step(t, targets[i].midi))
        t += 0.625
        # 安全性质: committed 绝不超前于已奏内容(伴奏不预言未奏音)
        assert 0 <= steps[k].committed_index <= i, \
            f"step{k}: committed={steps[k].committed_index} > 已奏 {i}"
    assert steps[-1].relocalization_pending is False


def test_backward_repeat_commits_after_confirmation():
    """合法回奏(反向): 方向确认语义独立 — 门槛前 committed 不跟随回跳,
    攒满连续确认后 committed 回退并递增 epoch(P0-C)。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    f = AdaptiveRelocFollower(_scale(12))
    t = 0.05
    steps = []
    for i in list(range(8)) + list(range(4, 8)) + [8]:
        steps.append(f.step(t, _scale(12)[i].midi))
        t += 0.625
    # 回奏第一音: 未确认 → committed 保持 7(伴奏不跟随回跳)
    assert steps[8].committed_index == 7, f"回跳即提交: {steps[8].committed_index}"
    assert steps[8].relocalization_pending is True
    # 回放 4,5,6 三连确认 → committed 回退到 6, epoch 递增
    assert steps[10].committed_index == 6, f"committed={steps[10].committed_index}"
    assert steps[10].committed_epoch >= 1


# ---------------------------------------------------------------------------
# V0.5-D Task 0: 状态机显式锁定 + 独立确认周期 + 歧义/消歧
# ---------------------------------------------------------------------------

def test_state_machine_explicit_states():
    """0.1: tracking / relocalizing / safety_pause / finished 显式锁定
    (评审实证: relocalizing 曾被遗留赋值覆盖为 safety_pause)。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    f = BeamSearchFollower(_scale(8))
    s = f.step(0.05, _scale(8)[0].midi)
    assert s.state == "tracking"

    f2 = AdaptiveRelocFollower(_scale(12))
    t = 0.05
    s2 = None
    for i in [0, 1, 2, 3, 100, 100, 11]:      # cw=2 < 安全阈值 4
        midi = 100 if i == 100 else _scale(12)[i].midi
        s2 = f2.step(t, midi)
        t += 0.625
    assert s2.state == "relocalizing", f"state={s2.state}(被覆盖?)"

    f3 = BeamSearchFollower(_scale(8))
    t = 0.1
    for tgt in _scale(8)[:4]:
        f3.step(t, tgt.midi)
        t += 0.625
    s3 = None
    for _ in range(4):                        # cw 达阈值 4
        s3 = f3.step(t, 100)
        t += 0.625
    assert s3.state == "safety_pause"


def test_relo_confirmation_requires_new_evidence():
    """0.2 对抗性: 10 音正常跟踪(旧 streak=10)后回奏 — 旧 streak 不得
    计入新位置确认; 新周期(相邻匹配 ×3)攒满才提交。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    targets = _scale(12)
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    steps = []
    for i in list(range(10)) + [4, 5, 6, 7]:
        steps.append(f.step(t, targets[i].midi))
        t += 0.625
    # 回奏首音: 旧 streak 已被结构位移清零 → 不得立即提交回退位置
    assert steps[10].committed_index == 9, f"提前提交: {steps[10].committed_index}"
    # 相邻确认 4→5→6 攒满 → committed 回退, epoch 递增
    assert steps[12].committed_index == 6, f"committed={steps[12].committed_index}"
    assert steps[12].committed_epoch >= 1


def test_ungated_committed_follows_best():
    """0.3: commit_gate=False 对照 — committed 跟随 best(transport 指标有效)。"""
    from engines.score_following.align_v22 import (
        AdaptiveRelocFollower,
        AdaptiveRelocParams,
    )

    targets = _scale(8)
    f = AdaptiveRelocFollower(targets,
                              params=AdaptiveRelocParams(commit_gate=False))
    t = 0.05
    steps = []
    for i in range(8):
        steps.append(f.step(t, targets[i].midi))
        t += 0.625
    for k, s in enumerate(steps):
        assert s.committed_index == k, f"step{k}: {s.committed_index}"
        assert s.relocalization_pending is False
    fin = f.step(t + 1.0, None)
    assert fin.state == "finished"
    assert fin.estimated_beats == 8.0     # 谱尾钳制 = onset 7 + dur 1(非 0 锚)


def test_periodic_melody_ambiguity_expressed():
    """0.3a 完全周期旋律: 歧义必须被表达(束位置分布 > 0)。"""
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    motif = [60, 62, 64, 65]
    targets = [ScoreTarget(f"t{i}", motif[i % 4], float(i), 1.0)
               for i in range(16)]
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    max_spread = 0
    for i in range(16):
        s = f.step(t, targets[i].midi)
        max_spread = max(max_spread, s.pos_spread)
        t += 0.625
    assert max_spread > 0, "周期旋律歧义未被表达(束单一化)"


def test_disambiguation_via_unique_tail():
    """0.3b 音高相同+不同续尾: 独有音构成新证据 → 消歧后提交正确位置。
    演奏 0-7, 跳到 12-15(周期内相位误差不可见), 续尾 5 音给出充足证据。"""
    motif = [60, 62, 64, 65]
    from engines.score_following.align_v22 import AdaptiveRelocFollower

    pitches = motif * 4 + [67, 69, 71, 72, 74]          # idx 16-20 独有续尾
    targets = [ScoreTarget(f"t{i}", p, float(i), 1.0)
               for i, p in enumerate(pitches)]
    f = AdaptiveRelocFollower(targets)
    t = 0.05
    steps = []
    max_spread = 0
    for i in list(range(8)) + list(range(12, 16)) + list(range(16, 21)):
        s = f.step(t, targets[i].midi)
        steps.append(s)
        max_spread = max(max_spread, s.pos_spread)
        t += 0.625
    assert max_spread > 0, "相位误差期间歧义未被表达"
    # 续尾证据攒满 → committed 提交到真实位置 20
    assert steps[-1].committed_index == 20, \
        f"committed={steps[-1].committed_index}"
    assert steps[-1].committed_epoch >= 1
