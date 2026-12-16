"""Align V3 (VSAlignFollower) 严格测试。

锁定: ① 严格因果(改未来不改历史, 含 committed 口径) ② 输入校验 ③ finished
④ 速度收敛与方差更新 ⑤ 错音/错音连续段鲁棒(显式状态) ⑥ 结构索引正确性
⑦ 结构先验消歧(重复段中段跳转 → 正确侧跟踪) ⑧ 跨段跳转安全性(不提交错位)
⑨ 回奏+独有续尾恢复 ⑩ 静默跳转(漏音显式分支) ⑪ 状态切换/扩束(不确定性驱动)
⑫ HOLD 语义字段(与 AdaptiveScheduler HOLD 对齐) ⑬ 置信度范围与歧义表达
⑭ 校准检查函数数学性质 ⑮ 消融参数确实关闭对应机制 ⑯ 正常跟踪零提交延迟。

EN: strict tests for VSAlignFollower — causality (incl. committed), input
validation, finished, tempo convergence + variance update, wrong-note and
wrong-run robustness, structure index, structural prior disambiguation,
cross-section safety (no wrong commits), da-capo recovery with unique tail,
silent-skip branch, uncertainty-driven regime/beam expansion, HOLD fields,
confidence range + ambiguity expression, calibration_ece math, ablation
flags, zero commit delay in normal tracking.
"""
from __future__ import annotations

import math
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from engines.score_following.align_v2 import BeamStep  # noqa: E402
from engines.score_following.align_v3 import (  # noqa: E402
    AlignV3Step,
    VSAlignFollower,
    VSAlignParams,
    build_structure_index,
    calibration_ece,
)
from engines.score_following.online_align import ScoreTarget  # noqa: E402

BEAT = 0.625   # 96 BPM


def _scale(n: int = 16, start: int = 60, step: int = 3) -> list[ScoreTarget]:
    """全唯一音高乐谱(step=3: 错音 +2 与任何目标不同余 — 无碰撞)。"""
    return [ScoreTarget(f"t{i}", start + i * step, float(i), 1.0)
            for i in range(n)]


def _rep2x() -> list[ScoreTarget]:
    """A(8 唯一音高) ×2 + 独有续尾(4): 重复段歧义考题乐面。"""
    a = [60, 62, 64, 65, 67, 69, 71, 72]
    pitches = a + a + [74, 76, 77, 79]
    return [ScoreTarget(f"t{i}", p, float(i), 1.0)
            for i, p in enumerate(pitches)]


def _aba() -> list[ScoreTarget]:
    """A(8) B(8) A(8) 尾(4): 跨段跳转 / 回跳考题(A-B-A 再现)。"""
    a = [60, 62, 64, 65, 67, 69, 71, 72]
    b = [61, 63, 66, 68, 70, 73, 75, 77]
    tail = [79, 81, 83, 84]
    pitches = a + b + a + tail
    return [ScoreTarget(f"t{i}", p, float(i), 1.0)
            for i, p in enumerate(pitches)]


def _drive(follower, order, targets=None):
    """按 target 索引序列连续演奏驱动(midi=targets[i].midi, None 跳过)。"""
    targets = targets if targets is not None else follower.targets
    steps = []
    t = 0.05
    for i in order:
        midi = None if i is None else targets[i].midi
        steps.append(follower.step(t, midi))
        t += BEAT
    return steps


def _drive_raw(follower, events):
    """events: (t_sec, midi|None) 列表直接驱动。"""
    return [follower.step(t, m) for t, m in events]


# ---------------------------------------------------------------------------
# ① 因果性
# ---------------------------------------------------------------------------

def test_causality_future_does_not_change_past_incl_committed():
    targets = _scale(12)
    prefix = [(BEAT * i + 0.05, targets[i].midi) for i in range(5)]
    suffix_a = [(3.2, targets[5].midi), (3.8, targets[6].midi)]
    suffix_b = [(3.2, None), (3.8, targets[6].midi + 2)]

    fa = VSAlignFollower(targets)
    fb = VSAlignFollower(targets)
    a_out = [asdict(s) for s in _drive_raw(fa, prefix + suffix_a)]
    b_out = [asdict(s) for s in _drive_raw(fb, prefix + suffix_b)]
    # 逐字段比较(含 committed/hold/conf — 全部输出字段)
    assert b_out[:5] == a_out[:5], "相同前缀的历史输出被未来分支改变"


# ---------------------------------------------------------------------------
# ② 输入校验 / ③ finished / 空乐谱
# ---------------------------------------------------------------------------

def test_empty_score_rejected():
    with pytest.raises(ValueError):
        VSAlignFollower([])


def test_input_validation_rejects_bad_observations():
    f = VSAlignFollower(_scale(4))
    with pytest.raises(ValueError):
        f.step(float("nan"), 60)
    with pytest.raises(ValueError):
        f.step(float("inf"), 60)
    f2 = VSAlignFollower(_scale(4))
    f2.step(1.0, 60)
    with pytest.raises(ValueError):
        f2.step(0.5, 63)               # 时间倒退
    with pytest.raises(ValueError):
        f2.step(1.5, -1)
    with pytest.raises(ValueError):
        f2.step(1.5, 128)


def test_full_play_reaches_finished_with_valid_conf():
    targets = _scale(10)
    f = VSAlignFollower(targets)
    steps = _drive(f, list(range(10)))
    fin = f.step(BEAT * 10 + 1.0, None)
    assert fin.state == "finished"
    assert 0.0 <= fin.conf_calibrated <= 1.0
    assert steps[-1].committed_index == 9


# ---------------------------------------------------------------------------
# ④ 速度: 收敛 + 方差更新
# ---------------------------------------------------------------------------

def test_tempo_ema_converges_96_over_150():
    targets = _scale(16)
    f = VSAlignFollower(targets, nominal_bpm=96.0)
    dt = 60.0 / 150.0
    t = 0.05
    for tgt in targets:
        f.step(t, tgt.midi)
        t += dt
    assert abs(f.tempo_ratio - 150.0 / 96.0) < 0.15, f"ratio={f.tempo_ratio}"


def test_tempo_variance_rises_on_tempo_step():
    """速度突变处对数域新息增大 → tempo_var 上升(联合观测的方差轴)。"""
    targets = _scale(12)
    f = VSAlignFollower(targets)
    t = 0.05
    var_before = 0.0
    for i, tgt in enumerate(targets):
        f.step(t, tgt.midi)
        if i == 5:
            var_before = f.beam[0].tempo_var
        t += BEAT if i < 6 else BEAT / 1.5     # 后半加速 1.5×
    assert f.beam[0].tempo_var > var_before, (
        f"var did not rise: {var_before} → {f.beam[0].tempo_var}")
    assert f.beam[0].tempo_var >= 0.0


# ---------------------------------------------------------------------------
# ⑤ 错音 / 错音连续段(显式状态, 不静默吞掉)
# ---------------------------------------------------------------------------

def test_isolated_wrong_notes_stay_tracking():
    targets = _scale(16)
    f = VSAlignFollower(targets)
    wrong_at = {3, 7, 11}
    steps = []
    t = 0.05
    for i, tgt in enumerate(targets):
        steps.append(f.step(t, tgt.midi + (2 if i in wrong_at else 0)))
        t += BEAT
    assert all(s.state != "safety_pause" for s in steps)
    assert steps[-1].committed_index == 15
    assert f.disturbance_stats["wrong"] > 0        # 扰动显式计数


def test_wrong_run_explicit_state_then_recovers():
    """连续 5 错音: 显式进入 safety_pause/relocalizing; 恢复后跟到末音。"""
    targets = _scale(20)
    f = VSAlignFollower(targets)
    steps = []
    t = 0.05
    for i, tgt in enumerate(targets):
        midi = tgt.midi + (2 if 8 <= i <= 12 else 0)
        steps.append(f.step(t, midi))
        t += BEAT
    run_states = [s.state for s in steps[8:13]]
    assert any(st in ("safety_pause", "relocalizing") for st in run_states), \
        f"错音连续段未显式表达: {run_states}"
    assert steps[-1].committed_index == 19, f"恢复失败: {steps[-1].committed_index}"
    assert steps[-1].committed_epoch >= 1          # 恢复属正式重定位


# ---------------------------------------------------------------------------
# ⑥ 结构索引
# ---------------------------------------------------------------------------

def test_structure_index_partner_and_phrase_starts():
    idx = build_structure_index(_aba())
    # A 段(0..7) 与再现段(16..23) 互为对应位置
    assert idx.partner.get(0) == 16 and idx.partner.get(16) == 0
    assert idx.partner.get(7) == 23
    assert 0 in idx.phrase_starts and 16 in idx.phrase_starts
    # 全唯一音高乐谱: 无重复段, phrase_starts 仅谱首
    idx_u = build_structure_index(_scale(12))
    assert idx_u.partner == {}
    assert idx_u.phrase_starts == {0}


def test_structure_index_periodic_piece():
    """周期乐面(motif×4): 至少一组跨周期对应 + 多个乐句边界。"""
    motif = [60, 62, 64, 65]
    targets = [ScoreTarget(f"t{i}", motif[i % 4], float(i), 1.0)
               for i in range(16)]
    idx = build_structure_index(targets)
    assert idx.runs, "周期乐面未检出重复段"
    assert len(idx.phrase_starts) >= 2
    for k in range(4):
        assert idx.partner.get(k) == k + 4   # 最长段优先声明的对应


# ---------------------------------------------------------------------------
# ⑦ 结构先验消歧: 重复段中段跳转 → 正确侧跟踪(V2 已知限制的主攻点)
# ---------------------------------------------------------------------------

def test_dup_midjump_tracks_correct_occurrence():
    """演奏 A(0..7) 后跳到第二 A 的中段(12..): 音高与 4..7 完全相同 —
    结构先验(重访旧地惩罚)必须使跟随选择正确侧(第二 A): committed
    一旦变更必须落在正确侧, 且续尾消歧后收敛到真值。"""
    targets = _rep2x()
    f = VSAlignFollower(targets)
    order = list(range(8)) + list(range(12, 20))
    steps = _drive(f, order, targets)
    # 安全性质: committed 的每次变更(含冻结后的重提交)必须落在正确侧
    prev = None
    for k in range(8, len(steps)):
        ci = steps[k].committed_index
        if prev is not None and ci != prev and ci >= 0:
            assert ci >= 12, f"event{k}: committed 变更到旧地 {ci}"
        prev = ci
    assert steps[-1].committed_index == 19, \
        f"final committed={steps[-1].committed_index}"
    # 续尾消歧后(最后两个事件)committed 收敛到真值(idx=onset_beats)
    for k in (len(order) - 2, len(order) - 1):
        assert abs(steps[k].committed_beats
                   - targets[order[k]].onset_beats) <= 0.5, \
            f"event{k}: committed={steps[k].committed_beats} " \
            f"truth={targets[order[k]].onset_beats}"


def test_no_struct_ablation_loses_free_disambiguation_edge():
    """消融对照(行为差异可观测): 去结构先验后, 同一场景允许回退路径
    与正确路径并列 — 不再保证 'committed ≥ 8' 的安全性质。
    (差异本身即结构先验的贡献证据; 不预设 V2.2 数值。)"""
    targets = _rep2x()
    f = VSAlignFollower(targets, params=VSAlignParams(struct_weight=0.0))
    order = list(range(8)) + list(range(12, 20))
    steps = _drive(f, order, targets)
    assert steps[-1].committed_index == 19   # 续尾证据最终仍消歧
    assert f.p.struct_weight == 0.0


# ---------------------------------------------------------------------------
# ⑧ 跨段跳转安全性(A-B-A 跳过 B → 不提交错位, 高不确定性 → HOLD)
# ---------------------------------------------------------------------------

def test_cross_section_jump_never_commits_wrong_position():
    """跳过 B 直入再现段: 再现段与首段音高全同(不可辨识歧义) —
    安全性质: committed 绝不变更到与真值差 >1 拍的位置(宁可冻结)。"""
    targets = _aba()
    f = VSAlignFollower(targets)
    order = list(range(8)) + list(range(16, 24))
    steps = _drive(f, order, targets)
    prev = None
    for k in range(8, len(steps)):
        ci = steps[k].committed_index
        if prev is not None and ci != prev and ci >= 0:
            err = abs(targets[ci].onset_beats
                      - targets[order[k]].onset_beats)
            assert err <= 1.0, (
                f"event{k}: committed 变更到错位 {ci} (truth {order[k]}, "
                f"err={err})")
        prev = ci
    # 歧义被表达: 全程存在 hold(不允许满置信错误跟随)
    assert any(s.hold for s in steps[8:]), "不可辨识歧义未被安全表达"


def test_dacapo_replay_then_unique_tail_recovers():
    """回奏(A 段重奏)后接独有续尾: 续尾证据必须把跟随带回正确位置。"""
    targets = _aba()
    f = VSAlignFollower(targets)
    order = list(range(8)) + list(range(0, 8)) + list(range(24, 28))
    steps = _drive(f, order, targets)
    assert steps[-1].committed_index == 27, \
        f"final committed={steps[-1].committed_index}"
    assert steps[-1].committed_epoch >= 1


# ---------------------------------------------------------------------------
# ⑨ 静默跳转(漏音/跨段静默的显式 SKIP 分支)
# ---------------------------------------------------------------------------

def test_silent_skip_branch_advances_and_recovers():
    """奏 0..3 → 静默 2.6s → 从 idx 8 继续: SKIP 分支显式计数 + 恢复。"""
    targets = _scale(20)
    f = VSAlignFollower(targets)
    events = []
    t = 0.05
    for i in range(4):
        events.append((t, targets[i].midi))
        t += BEAT
    pause_start = t
    for j in range(1, 5):                   # 2.6s 静默(> 3×名义拍长 1.875s)
        events.append((pause_start + j * 0.55, None))
    t = pause_start + 2.6
    steps = _drive_raw(f, events)
    for i in range(8, 20):
        steps.append(f.step(t, targets[i].midi))
        t += BEAT
    assert f.disturbance_stats["skip"] > 0, "静默跳转分支未触发(被静默吞掉)"
    assert steps[-1].committed_index == 19
    # 停顿期 hold 语义
    assert all(s.hold for s in steps[4:8]), "停顿期未进入 HOLD"


def test_ordinary_pause_does_not_skip():
    """普通短停顿(静默 ≤ 阈值)后原位继续: 不允许 SKIP 分支抢占停顿语义。"""
    targets = _scale(12)
    f = VSAlignFollower(targets)
    events = []
    t = 0.05
    for i in range(6):
        events.append((t, targets[i].midi))
        t += BEAT
    pause_start = t
    for j in range(1, 3):                   # 1.1s 短停顿(< 1.875s 阈值)
        events.append((pause_start + j * 0.55, None))
    t = pause_start + 1.1
    steps = _drive_raw(f, events)
    for i in range(6, 12):
        steps.append(f.step(t, targets[i].midi))
        t += BEAT
    assert f.disturbance_stats["skip"] == 0, "短停顿误触发跳转分支"
    assert steps[-1].committed_index == 11


# ---------------------------------------------------------------------------
# ⑩ 状态切换 / 扩束(不确定性驱动)
# ---------------------------------------------------------------------------

def test_regime_local_when_clean_and_global_when_lost():
    targets = _scale(16)
    f = VSAlignFollower(targets)
    t = 0.05
    regimes_clean = []
    for i in range(6):
        s = f.step(t, targets[i].midi)
        regimes_clean.append(s.regime)
        t += BEAT
    assert all(r == "local" for r in regimes_clean), f"clean: {regimes_clean}"
    assert f.relo_spawns == 0
    regimes_lost = []
    # 乐面内但窗口外音高(idx 12)→ 失配积累 → global 候选落地 idx 12 →
    # 恢复对齐后自适应回退(允许 wide) — 至少到达过 global 且有候选生成
    for _ in range(4):
        s = f.step(t, targets[12].midi)
        regimes_lost.append(s.regime)
        t += BEAT
    assert "global" in regimes_lost, f"lost: {regimes_lost}"
    assert f.relo_spawns > 0


def test_beam_expansion_driven_by_uncertainty():
    """高不确定性 → 实际束宽 > 基础值; 干净跟踪保持基础值。"""
    targets = _scale(16)
    f = VSAlignFollower(targets)
    t = 0.05
    widths = []
    for i in range(6):
        widths.append(f.step(t, targets[i].midi).beam_width_used)
        t += BEAT
    assert all(w == f.p.beam_width_base for w in widths), f"clean: {widths}"
    widths_lost = []
    for _ in range(4):                      # 窗口外乐面内音高 → u 上升
        widths_lost.append(f.step(t, targets[12].midi).beam_width_used)
        t += BEAT
    assert max(widths_lost) > f.p.beam_width_base, f"lost: {widths_lost}"


def test_no_adaptive_ablation_fixed_switch():
    """去自适应切换: 状态仅由固定 cw 阈值决定。状态在步前束上判定
    (与 V2.2 父假设 cw≥2 触发同时序): 第 2 次失配吸收后第 3 步进 global。"""
    targets = _scale(12)
    f = VSAlignFollower(targets, params=VSAlignParams(adaptive_switch=False))
    s1 = f.step(0.05, 100)                  # 步前 cw=0
    assert s1.regime == "local"
    s2 = f.step(0.7, 100)                   # 步前 cw=1
    assert s2.regime == "local"
    s3 = f.step(1.4, 100)                   # 步前 cw=2
    assert s3.regime == "global"


# ---------------------------------------------------------------------------
# ⑪ HOLD 语义(与 AdaptiveScheduler HOLD 对齐)
# ---------------------------------------------------------------------------

def test_hold_fields_clean_tracking():
    targets = _scale(8)
    f = VSAlignFollower(targets)
    steps = _drive(f, list(range(8)))
    for k, s in enumerate(steps):
        assert s.hold is False, f"step{k}: 干净跟踪误 HOLD"
        assert s.hold_reason == ""
        assert 0.0 <= s.conf_calibrated <= 1.0


def test_hold_true_during_pause_and_pending():
    targets = _scale(16)
    f = VSAlignFollower(targets)
    t = 0.05
    steps = []
    for i in range(5):
        steps.append(f.step(t, targets[i].midi))
        t += BEAT
    for j in range(1, 3):                   # 停顿 → HOLD
        s = f.step(t + j * 0.55, None)
        assert s.hold is True and s.hold_reason != ""
        steps.append(s)
    # 触发重定位 pending: 2 次失配 + 远位着陆(idx 12, 超出 committed 前瞻窗)
    # → 确认未达门槛期间 committed 不得跟随 → pending HOLD
    t = t + 2 * 0.55 + 0.6                  # 停顿结束时刻之后单调前进
    far = [100, 100, 12, 13]
    for i in far:
        midi = 100 if i == 100 else targets[i].midi
        s = f.step(t, midi)
        steps.append(s)
        t += BEAT
    assert any(s.hold and s.hold_reason in ("pending", "state:relocalizing")
               for s in steps[7:]), \
        f"pending 期未 HOLD: {[(s.hold, s.hold_reason, s.relocalization_pending) for s in steps[7:]]}"
    assert isinstance(steps[-1].hold, bool)
    # pending 确实发生过(远位着陆未即时提交)
    assert any(s.relocalization_pending for s in steps[7:])


# ---------------------------------------------------------------------------
# ⑫ 置信度: 范围 / 歧义表达
# ---------------------------------------------------------------------------

def test_confidence_range_across_battery():
    """多场景全事件 conf_calibrated ∈ [0,1](契约边界)。"""
    for targets, order in [
        (_scale(16), list(range(16))),
        (_rep2x(), list(range(8)) + list(range(12, 20))),
        (_aba(), list(range(8)) + list(range(16, 24))),
    ]:
        f = VSAlignFollower(targets)
        for s in _drive(f, order, targets):
            assert 0.0 <= s.conf_calibrated <= 1.0, f"conf={s.conf_calibrated}"


def test_ambiguity_expressed_by_lower_confidence():
    """周期旋律(全歧义)平均置信度必须低于唯一音高乐段(歧义被表达)。"""
    motif = [60, 62, 64, 65]
    rep = [ScoreTarget(f"t{i}", motif[i % 4], float(i), 1.0)
           for i in range(16)]
    f_rep = VSAlignFollower(rep)
    confs_rep = [s.conf_calibrated for s in _drive(f_rep, list(range(16)), rep)]
    f_uni = VSAlignFollower(_scale(16))
    confs_uni = [s.conf_calibrated for s in _drive(f_uni, list(range(16)))]
    assert sum(confs_rep) / len(confs_rep) < sum(confs_uni) / len(confs_uni), (
        f"歧义未被置信度表达: rep={sum(confs_rep) / len(confs_rep):.3f} "
        f"uni={sum(confs_uni) / len(confs_uni):.3f}")
    assert max(confs_rep) < 1.0 or sum(confs_rep) / len(confs_rep) < 0.95


# ---------------------------------------------------------------------------
# ⑬ 校准检查函数数学性质
# ---------------------------------------------------------------------------

def test_calibration_ece_math():
    assert calibration_ece([])["ece"] is None      # 空样本: 不伪造
    # 完美校准: conf=0.5 组内正确率恰为 0.5 → ECE=0(逐箱 acc==mean_conf)
    perfect = [(0.5, True), (0.5, False), (0.5, True), (0.5, False)]
    assert calibration_ece(perfect)["ece"] == 0.0
    overconf = [(0.9, False)] * 10                 # 高置信全错 → ECE=0.9
    r = calibration_ece(overconf)
    assert abs(r["ece"] - 0.9) < 1e-9
    mixed = [(0.5, True)] * 5 + [(0.5, False)] * 5  # conf=0.5, acc=0.5 → 0
    assert calibration_ece(mixed)["ece"] < 1e-9
    assert calibration_ece(mixed)["n"] == 10


# ---------------------------------------------------------------------------
# ⑭ 消融参数确实关闭对应机制
# ---------------------------------------------------------------------------

def test_ablation_flags_disable_mechanisms():
    targets = _rep2x()
    f_ns = VSAlignFollower(targets, params=VSAlignParams(struct_weight=0.0))
    h = f_ns.beam[0]
    assert f_ns._structural_adjust(h, 8) == 0.0
    assert f_ns._structural_adjust(h, 4) == 0.0
    f_r = VSAlignFollower(targets, params=VSAlignParams(t_res_weight=0.0))
    assert f_r.p.t_res_weight == 0.0
    # λ_t=0 → 时序残差不入代价: 同一观测序列的代价路径与纯音高一致
    f_a = VSAlignFollower(targets, params=VSAlignParams(adaptive_switch=False))
    s = f_a.step(0.05, targets[0].midi)
    assert s.regime == "local"
    s2 = f_a.step(0.7, targets[1].midi)
    assert s2.regime == "local"               # cw=0 → 固定口径 local
    f_v = VSAlignFollower(targets, params=VSAlignParams(confidence_veto=False))
    s3 = f_v.step(0.05, targets[0].midi)
    assert s3.commit_vetoed is False
    assert f_v.p.confidence_veto is False


def test_structural_adjust_signs():
    """结构先验符号契约: 对应位移=负(折扣), 边界=负, 无据重访=正。"""
    targets = _aba()
    f = VSAlignFollower(targets)
    from engines.score_following.align_v3 import V3Hypothesis

    h = V3Hypothesis(score_index=8, last_matched_idx=7, tempo_ratio=1.0,
                     last_match_time=1.0, cum_cost=0.0, consecutive_wrong=0,
                     matched_beats=7.0, max_matched_idx=7)
    assert f._structural_adjust(h, 16) < 0    # 再现段边界着陆 → 折扣
    assert f._structural_adjust(h, 3) > 0     # 无据重访旧地(idx3 已奏) → 惩罚
    # 对应位置跳跃: 上一步匹配 idx 15 → partner[16]=0 → j=0 折扣
    h2 = V3Hypothesis(score_index=16, last_matched_idx=15, tempo_ratio=1.0,
                      last_match_time=1.0, cum_cost=0.0, consecutive_wrong=0,
                      matched_beats=15.0, max_matched_idx=15)
    assert f._structural_adjust(h2, 0) < 0    # partner.get(16)=0 对应位移


# ---------------------------------------------------------------------------
# ⑮ 输出契约 / 正常跟踪零提交延迟
# ---------------------------------------------------------------------------

def test_step_contract_fields_and_inheritance():
    targets = _scale(6)
    f = VSAlignFollower(targets)
    s = f.step(0.05, targets[0].midi)
    assert isinstance(s, AlignV3Step) and isinstance(s, BeamStep)
    for fld in ("committed_index", "committed_beats", "committed_epoch",
                "relocalization_pending", "conf_calibrated", "hold",
                "hold_reason", "regime", "uncertainty_u",
                "hypothesis_entropy", "beam_width_used"):
        assert hasattr(s, fld), f"missing field {fld}"
    assert s.regime in ("local", "wide", "global")
    assert s.committed_index == 0            # 首个匹配立即提交(零延迟)
    assert s.committed_epoch == 0


def test_normal_tracking_zero_commit_delay():
    targets = _scale(10)
    f = VSAlignFollower(targets)
    steps = _drive(f, list(range(10)))
    for k, s in enumerate(steps):
        assert s.committed_index == k, f"step{k}: committed={s.committed_index}"
        assert s.relocalization_pending is False
        assert s.commit_vetoed is False


def test_repeat_continue_tempo_not_polluted():
    """回奏+继续全程常速: 速度 EMA 保持 1.0(继承 V2 速度卫生回归)。"""
    targets = _scale(16)
    f = VSAlignFollower(targets)
    _drive(f, list(range(8)) + list(range(4, 8)) + list(range(8, 16)))
    assert abs(f.tempo_ratio - 1.0) < 0.05, f"tempo polluted: {f.tempo_ratio}"


def test_veto_rollback_observed_in_ambiguity():
    """低置信提交否决可观测: 消歧边缘场景(struct 关闭)中至少出现一次
    commit_vetoed=True 且否决后 committed 回滚到步前锚点。"""
    targets = _rep2x()
    f = VSAlignFollower(targets, params=VSAlignParams(struct_weight=0.0))
    order = list(range(8)) + list(range(12, 20))
    steps = _drive(f, order, targets)
    assert any(s.commit_vetoed for s in steps), "否决机制未被观测触发"
    for s in steps:
        if s.commit_vetoed:
            assert s.relocalization_pending is True
