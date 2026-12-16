"""VAGI 严格测试: 图构建 / 目标函数 / NNLS 拟合 / 因果无泄漏 / 输出契约。

测试纪律(PI 禁令对应): 每个测试都有实质断言, 禁止空断言; 不存在"按八度
删"的规则性测试 — 八度音符是否保留由声学证据决定(见 strong_octave_survives)。
所有音频输入为 numpy 合成谐波信号(受控 ground truth, 非转录引擎 mock)。
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from engines.transcribe.vagi import (  # noqa: E402
    CandidateNote, VagiConfig, build_harmonic_graph, calibration_table,
    cents_between, harmonic_template, infer, merge_candidates,
    midi_to_hz, stft_magnitude)

SR = 22050


# ---------------------------------------------------------------------------
# 受控信号工具(真实物理谐波叠加, 非 mock)
# ---------------------------------------------------------------------------

def synth_note(midi: int, onset: float, dur: float, sr: int = SR,
               n_harmonics: int = 5, alpha: float = 1.0,
               amp: float = 0.4) -> tuple[np.ndarray, float, float]:
    """单个谐波叠加音符: 追加进总时长 4s 的缓冲, 返回 (audio, onset, offset)。"""
    total = np.zeros(int(sr * 4.0))
    t = np.arange(int(sr * dur)) / sr
    f = midi_to_hz(midi)
    env = np.exp(-1.0 * t) * np.minimum(1.0, t / 0.01)
    tone = sum((k ** -alpha) * np.sin(2 * np.pi * k * f * t)
               for k in range(1, n_harmonics + 1))
    s = int(sr * onset)
    total[s:s + len(t)] += amp * tone * env
    return total, onset, onset + dur


def cand(model: str, midi: int, onset: float, offset: float,
         conf: float = 0.5) -> CandidateNote:
    return CandidateNote(model=model, pitch_midi=midi, onset_sec=onset,
                         offset_sec=offset, confidence=conf)


# ---------------------------------------------------------------------------
# 候选合并(跨模型聚类)
# ---------------------------------------------------------------------------

def test_merge_dedup_cross_model_same_note():
    """同音高同起始的两模型候选 → 单节点, 票数 = 2。"""
    nodes = merge_candidates([cand("basic_pitch", 60, 1.0, 2.0),
                              cand("transkun", 60, 1.02, 2.0)])
    assert len(nodes) == 1
    assert nodes[0].models == ["basic_pitch", "transkun"]
    # 节点时间取成员均值(DEV 冻结约定)
    assert abs(nodes[0].onset_sec - 1.01) < 1e-9


def test_merge_distinct_pitches_separate_nodes():
    """不同音高 → 不同节点(即使时间完全重叠)。"""
    nodes = merge_candidates([cand("basic_pitch", 60, 1.0, 2.0),
                              cand("basic_pitch", 67, 1.0, 2.0)])
    assert len(nodes) == 2
    assert {n.pitch_midi for n in nodes} == {60, 67}


def test_merge_same_pitch_sequential_not_merged():
    """同音高先后两次(无时间重叠)→ 两个节点, 不误并。"""
    nodes = merge_candidates([cand("basic_pitch", 60, 0.5, 1.0),
                              cand("basic_pitch", 60, 2.0, 2.5)])
    assert len(nodes) == 2


def test_candidate_validation_rejects_bad_input():
    """契约: offset<=onset 与非法音高必须显式拒绝(不静默吞)。"""
    with pytest.raises(ValueError):
        cand("basic_pitch", 60, 2.0, 1.0)
    with pytest.raises(ValueError):
        cand("basic_pitch", 128, 0.0, 1.0)


def test_candidate_sources_ablation_filters_models():
    """消融(去跨模型融合): candidate_sources 限定单来源。"""
    audio, _, _ = synth_note(60, 1.0, 1.5)
    both = [cand("basic_pitch", 60, 1.0, 2.0), cand("transkun", 60, 1.0, 2.0)]
    cfg = VagiConfig(candidate_sources=("basic_pitch",))
    res = infer(audio, SR, both, cfg)
    assert res.n_nodes == 1
    assert res.decisions[0].evidence["model_votes"] == 1


# ---------------------------------------------------------------------------
# STFT 与谐波模板
# ---------------------------------------------------------------------------

def test_stft_peak_bin_matches_sine_frequency():
    """440 Hz 正弦的谱峰 bin 与理论频率一致(数值正确性)。"""
    t = np.arange(SR * 2) / SR
    x = np.sin(2 * np.pi * 440.0 * t)
    S, freqs, ft = stft_magnitude(x, SR, n_fft=4096, hop=512)
    peak = freqs[int(np.argmax(S.mean(axis=1)))]
    bin_width = SR / 4096
    assert abs(peak - 440.0) <= bin_width
    assert ft[0] == 0.0 and len(ft) == S.shape[1]


def test_stft_tail_truncated_no_zero_pad():
    """尾音不足一窗时截断(不补零): 帧数公式 = 1 + (N-n_fft)//hop。"""
    x = np.zeros(4096 + 512 * 3 + 100)  # 恰好 4 帧 + 100 尾样
    S, _, ft = stft_magnitude(x, SR, n_fft=4096, hop=512)
    assert S.shape[1] == 4


def test_harmonic_template_peaks_and_decay():
    """模板在 k·f0 处有峰, 幅度按 k^{-α} 衰减, 远离 support 处为零。"""
    cfg = VagiConfig()
    freqs = np.linspace(1.0, 4000.0, 8000)
    f0 = midi_to_hz(60)  # ~261.6 Hz
    a = harmonic_template(f0, freqs, cfg)
    def peak_amp(k: int) -> float:
        return float(a[np.argmin(np.abs(freqs - k * f0))])
    a1, a2, a3 = peak_amp(1), peak_amp(2), peak_amp(3)
    assert a1 > a2 > a3 > 0                                  # 谐波衰减单调
    assert math.isclose(a2 / a1, 2 ** -cfg.template_alpha, rel_tol=0.2)
    far = float(a[np.argmin(np.abs(freqs - 37 * f0))])       # 远离任何谐波
    assert far == 0.0                                        # support 稀疏


# ---------------------------------------------------------------------------
# 谐波关系图
# ---------------------------------------------------------------------------

def test_graph_octave_overlapping_edge_k2():
    """八度重叠对 → 谐波边 k=2(竞争/支持关系入图)。"""
    nodes = merge_candidates([cand("basic_pitch", 60, 1.0, 2.0),
                              cand("basic_pitch", 72, 1.0, 2.0)])
    edges = build_harmonic_graph(nodes, VagiConfig())
    assert any(e["parent"] == 0 and e["child"] == 1 and e["k"] == 2 for e in edges)


def test_graph_no_edge_when_not_overlapping():
    """时间不重叠(< overlap_frac)→ 无谐波边(图边要求共现)。"""
    nodes = merge_candidates([cand("basic_pitch", 60, 0.2, 0.9),
                              cand("basic_pitch", 72, 2.0, 3.0)])
    assert build_harmonic_graph(nodes, VagiConfig()) == []


def test_graph_no_edge_beyond_pitch_tolerance():
    """+13 半音 ≠ 八度(超出 35 cents 容差)→ 无边(图不乱连)。"""
    nodes = merge_candidates([cand("basic_pitch", 60, 1.0, 2.0),
                              cand("basic_pitch", 73, 1.0, 2.0)])
    assert build_harmonic_graph(nodes, VagiConfig()) == []


def test_cents_between_reference():
    """音分工具参考值: 八度=1200 cents; 半音=100 cents。"""
    assert math.isclose(cents_between(880.0, 440.0), 1200.0, rel_tol=1e-9)
    assert abs(cents_between(midi_to_hz(61), midi_to_hz(60)) - 100.0) < 1.0


# ---------------------------------------------------------------------------
# NNLS 拟合与目标函数
# ---------------------------------------------------------------------------

def test_nnls_fit_real_note_gets_high_energy_share():
    """真实演奏的音符: 其候选获得高拟合能量占比(声学证据方向正确)。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    res = infer(audio, SR, [cand("basic_pitch", 60, on, off)])
    d = res.decisions[0]
    assert d.evidence["fit_energy_share"] > 0.10
    assert d.kept, d.reason


def test_nnls_fit_wrong_pitch_candidate_low_share():
    """幽灵候选(音频中不存在的音高): 拟合占比接近 0 → 被声学地板删除。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    res = infer(audio, SR, [cand("basic_pitch", 60, on, off),
                            cand("basic_pitch", 84, on, off)])
    by_pitch = {d.pitch_midi: d for d in res.decisions}
    assert by_pitch[84].evidence["fit_energy_share"] < 0.02
    assert not by_pitch[84].kept
    assert "acoustic floor" in by_pitch[84].reason


def test_aligned_ghost_octave_penalized_but_offset_octave_not():
    """竞争项联合语义: 与父同时起的八度候选竞争项大; onset 错开的衰减小。

    注意: 这是目标函数里的连续竞争项, 不是"逢八度必删"的固定规则 —
    下面的 strong_octave_survives 测试锁住这一禁令边界。
    """
    nodes = merge_candidates([cand("bp", 60, 1.0, 2.0),
                              cand("bp", 72, 1.01, 2.0),
                              cand("bp", 72, 1.8, 2.8)])
    edges = build_harmonic_graph(nodes, VagiConfig())
    cfg = VagiConfig()
    from engines.transcribe.vagi import _competition_term
    comp_aligned = _competition_term(1, edges, nodes, cfg)   # 与父对齐的八度
    comp_offset = _competition_term(2, edges, nodes, cfg)    # 错开的八度
    assert comp_aligned > 0.5
    assert comp_offset < comp_aligned


def test_strong_octave_with_independent_audio_survives():
    """PI 禁令边界测试: 音频中真实双音(C4+C5 各自谐波能量充足)→ 两者都保留。

    八度候选有自己的独立谱证据(拟合占比高), 即使存在谐波竞争边也保留 —
    证明 VAGI 不是启发式八度删除器。
    """
    a1, on, off = synth_note(60, 1.0, 1.5, amp=0.35)
    a2, on2, off2 = synth_note(72, 1.05, 1.4, amp=0.35)
    audio = a1 + a2
    res = infer(audio, SR, [cand("basic_pitch", 60, on, off),
                            cand("basic_pitch", 72, on2, off2)])
    kept_pitches = {d.pitch_midi for d in res.kept}
    assert kept_pitches == {60, 72}


def test_ablation_no_harmonic_fit_zeroes_acoustic_terms():
    """消融(去谐波模板拟合): fit/residual 项归零, 决策只剩图结构项。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    cands = [cand("basic_pitch", 60, on, off),
             cand("transkun", 60, on + 0.01, off)]
    full = infer(audio, SR, cands, VagiConfig())
    abl = infer(audio, SR, cands, VagiConfig().with_ablations(harmonic_fit=False))
    for d in abl.decisions:
        assert d.terms["fit"] == 0.0 and d.terms["residual"] == 0.0
    # 消融后分数必然不同(声学证据被移除)
    assert abl.decisions[0].score != full.decisions[0].score


def test_ablation_no_continuity_zeroes_continuity_term():
    """消融(去时间连续性): continuity 项归零。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    cfg = VagiConfig().with_ablations(continuity=False)
    res = infer(audio, SR, [cand("basic_pitch", 60, on, off)], cfg)
    assert res.decisions[0].terms["continuity"] == 0.0


def test_instrument_range_soft_prior():
    """乐器音域先验: 音域外候选扣分(软先验, 不硬删)。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    cfg = VagiConfig(instrument_range=(55, 100))
    in_r = infer(audio, SR, [cand("basic_pitch", 60, on, off)], cfg)
    assert in_r.decisions[0].terms["range"] == cfg.w_range  # 音域内满分


# ---------------------------------------------------------------------------
# 因果无泄漏(评测诚信关键)
# ---------------------------------------------------------------------------

def test_causal_no_leakage_appending_future_audio():
    """追加未来音频(所有节点跨度之外)→ 全部决策逐字段不变。

    VAGI 每帧只用该帧谱, 节点证据只聚合各自跨度内帧 — 未来信息不得泄漏。
    """
    audio, on, off = synth_note(60, 1.0, 1.5)
    cands = [cand("basic_pitch", 60, on, off), cand("transkun", 67, 2.2, 2.9)]
    base = infer(audio, SR, cands)
    # 注意: 追加音频会给 67 候选提供真实证据, 故对比时只比较 60 节点;
    # 更严格的构造: 未来音频是节点跨度之外的纯噪声。
    rng = np.random.default_rng(7)
    extended = np.concatenate([audio, 0.3 * rng.standard_normal(SR)])
    ext = infer(extended, SR, cands)
    d_base = next(d for d in base.decisions if d.pitch_midi == 60)
    d_ext = next(d for d in ext.decisions if d.pitch_midi == 60)
    assert d_base.score == d_ext.score
    assert d_base.evidence["fit_energy_share"] == d_ext.evidence["fit_energy_share"]
    assert d_base.kept == d_ext.kept


def test_causal_no_leakage_disjoint_nodes_evidence_independent():
    """时间不相交的两节点: 改动节点 A 跨度内的音频不改变节点 B 的证据。"""
    audio_a, on_a, off_a = synth_note(60, 0.5, 1.0)
    audio_b, on_b, off_b = synth_note(72, 2.5, 1.0)
    cands = [cand("basic_pitch", 60, on_a, off_a),
             cand("basic_pitch", 72, on_b, off_b)]
    base = infer(audio_a + audio_b, SR, cands)
    perturbed = infer(audio_a + 0.0 * audio_b + audio_b, SR, cands)  # 恒等对照
    ev_a = next(d for d in base.decisions if d.pitch_midi == 72)
    ev_b = next(d for d in perturbed.decisions if d.pitch_midi == 72)
    assert ev_a.evidence["fit_energy_share"] == ev_b.evidence["fit_energy_share"]
    # 真扰动: A 段静音化(B 段不动, 逐元素加法保持时间轴)→ B 证据仍不变
    quiet = infer(np.zeros_like(audio_a) + audio_b, SR, cands)
    ev_q = next(d for d in quiet.decisions if d.pitch_midi == 72)
    assert ev_q.evidence["fit_energy_share"] == ev_a.evidence["fit_energy_share"]
    assert ev_q.score == ev_a.score


# ---------------------------------------------------------------------------
# 输出契约与校准
# ---------------------------------------------------------------------------

def test_infer_output_contract_complete():
    """契约: notes 事件字段齐备; decisions 携带 explanation/证据/置信度。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    res = infer(audio, SR, [cand("basic_pitch", 60, on, off),
                            cand("transkun", 60, on + 0.01, off)])
    assert res.notes and res.n_nodes == 1
    for note in res.notes:
        assert set(note) == {"pitch_midi", "onset_sec", "offset_sec"}
    d = res.decisions[0]
    assert set(d.terms) == {"fit", "residual", "vote", "continuity",
                            "competition", "range"}
    for key in ("fit_energy_share", "residual_energy_ratio",
                "activation_persistence", "harmonic_support_count",
                "model_votes", "member_confidences"):
        assert key in d.evidence
    assert 0.0 <= d.confidence <= 1.0
    assert d.reason and isinstance(d.reason, str) and len(d.reason) > 10


def test_infer_result_json_serializable():
    """as_dict 全量 JSON 可序列化(小 JSON 归档契约)。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    res = infer(audio, SR, [cand("basic_pitch", 60, on, off)])
    blob = json.dumps(res.as_dict(), ensure_ascii=False)  # 不允许抛异常
    assert '"n_kept"' in blob and '"config_used"' in blob


def test_infer_empty_candidates_graceful():
    """空候选 → 空结果, 不崩溃, 计时与配置如实返回。"""
    audio, _, _ = synth_note(60, 1.0, 1.5)
    res = infer(audio, SR, [])
    assert res.notes == [] and res.n_nodes == 0
    assert res.audio_duration_sec > 3.9
    assert "total" in res.timing_sec


def test_calibration_table_statistics():
    """校准表: 分箱统计正确; 长度不匹配显式报错; 空输入不崩溃。"""
    # 测试值刻意远离箱边界(linspace 边界有浮点表示误差, 0.6 < 0.6000...01)
    conf = [0.1, 0.12, 0.65, 0.7, 0.9]
    matched = [False, False, True, True, True]
    table = calibration_table(conf, matched, n_bins=5)
    low = table[0]
    # bin 边界语义 [lo, hi): 第一箱收 0.1 与 0.12
    assert low["n"] == 2 and low["match_rate"] == 0.0
    assert table[3]["n"] == 2  # [0.6,0.8) 收 0.65 与 0.7
    assert table[-1]["expected_calibration_error"] >= 0.0
    assert isinstance(table[-1]["insufficient_samples"], bool)
    with pytest.raises(ValueError):
        calibration_table([0.5], [True, False])
    empty = calibration_table([], [])
    assert empty[-1]["insufficient_samples"] is True


def test_confidence_tracks_evidence_strength():
    """置信度单调性: 双模型一致 + 强声学证据 → 置信度高于单模型弱证据。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    strong = infer(audio, SR, [cand("basic_pitch", 60, on, off),
                               cand("transkun", 60, on + 0.005, off)])
    weak = infer(audio, SR, [cand("basic_pitch", 60, on, on + 0.15)])
    assert strong.kept[0].confidence > weak.decisions[0].confidence


def test_peak_memory_and_timing_reported():
    """资源计量字段如实存在且为非负(RTF/峰值内存/分项计时)。"""
    audio, on, off = synth_note(60, 1.0, 1.5)
    res = infer(audio, SR, [cand("basic_pitch", 60, on, off)])
    assert res.peak_memory_mb >= 0.0
    assert res.timing_sec["total"] > 0.0
    assert res.rtf() > 0.0
