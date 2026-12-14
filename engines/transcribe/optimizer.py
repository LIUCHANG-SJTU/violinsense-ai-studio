"""ViolinSense-Transcribe 结构化音符优化器(V1.2 协议修正版)。

V1.1 → V1.2 修正(评审 §三, 2026-12-14):
  1. 双向谐波关系真正生效: 先取绝对音高差 ratio = 2^(|ΔMIDI|/12), 再分方向
     (subharmonic: cand 低于关联音 / overtone: cand 高于关联音) — V1.1 在
     比值检查处就把 overtone 方向过滤掉了, 分支不可达。
  2. 关联判定加入 cents 容差(max_harmonic_error_cents), 等律/纯律偏差显式量化。
  3. 同音去重改为真实语义: 同 pitch + 时间区间重叠 + 起音间隔 < 50ms →
     重复事件, 保留强度代理较高者; 不再用 round(onset,1) 粗粒度合并。
  4. 乐器语义修正: 小提琴可双音/和弦 — monophonic 仅作为显式启用的练习模式;
     instrument 记录进证据, 默认不影响判决。
  5. Basic Pitch amplitude = 未校准的强度代理, 不称"置信度概率"。

幽灵音判定: 谐波关系成立 + 独立性证据(起音/时值/振幅)投票不足 → 拒绝。
真实八度和弦凭独立证据保留 — 不因谐波关系直接删除任何候选。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class NoteCandidate:
    """统一候选音符表示(BP note_events 或任何 AMT 输出)。

    confidence = BP amplitude — 未校准的强度代理(uncalibrated strength proxy)。
    """
    pitch: int
    onset: float
    offset: float
    confidence: float = 1.0

    @property
    def duration(self) -> float:
        return max(0.0, self.offset - self.onset)


@dataclass
class NoteDecision:
    pitch: int
    onset: float
    offset: float
    kept: bool
    reason: str
    evidence: dict = field(default_factory=dict)


@dataclass
class OptimizerParams:
    """结构化推理超参数 — 只允许在 DEV/VALIDATION 上调, LOCKED TEST 冻结。"""
    harmonic_ratios: tuple = (2.0, 3.0, 4.0, 6.0)
    eps_onset: float = 0.03                  # 起音一致性容差(秒)
    min_overlap_ratio: float = 0.8           # 幽灵音时长需大部分落在关联音区间
    max_harmonic_error_cents: float = 25.0   # 等律 vs 纯律偏差上限(音分)
    indep_onset_sec: float = 0.045           # 独立起音证据阈值
    indep_dur_ratio: float = 0.75            # 独立时值证据阈值
    indep_amp_ratio: float = 0.55            # 独立强度证据阈值
    dedup_onset_gap_sec: float = 0.05        # 同音重复事件的起音间隔判定
    dedup_overlap_ratio: float = 0.5         # 同音重复事件的时间重叠判定
    monophonic: bool = False                 # 显式启用的单声部练习模式(非物理约束)


def _overlap_len(a_s: float, a_e: float, b_s: float, b_e: float) -> float:
    return max(0.0, min(a_e, b_e) - max(a_s, b_s))


def _harmonic_relation(
    cand: NoteCandidate, other: NoteCandidate, params: OptimizerParams
) -> dict | None:
    """对称谐波关系判定(V1.2 修复): ratio = 2^(|ΔMIDI|/12) 先行, 方向后分。

    BP 幽灵音两个方向:
      subharmonic — cand 低于关联音(如 48 对三和弦 60/64/67)
      overtone    — cand 高于关联音(如 84=C6 对 C5=72)
    幽灵音不能早于其关联真音出现(两方向同判)。
    返回 {'other', 'k', 'direction', 'error_cents', 'overlap_ratio'} 或 None。
    """
    semis = abs(other.pitch - cand.pitch)
    if semis == 0:
        return None                          # 同音 → 走去重逻辑, 不进谐波图
    ratio = 2.0 ** (semis / 12.0)
    k = round(ratio)
    if k not in params.harmonic_ratios:
        return None
    error_cents = abs(1200.0 * math.log2(ratio / k))
    if error_cents > params.max_harmonic_error_cents:
        return None                          # 等律/纯律偏差超容差 → 非谐波
    ov = _overlap_len(cand.onset, cand.offset, other.onset, other.offset)
    ov_ratio = ov / max(cand.duration, 1e-6)
    if ov_ratio < params.min_overlap_ratio:
        return None
    direction = "subharmonic" if other.pitch > cand.pitch else "overtone"
    if cand.onset < other.onset - params.eps_onset:
        return None                          # 幽灵音不早于关联真音出现
    return {
        "other": other,
        "k": k,
        "direction": direction,
        "error_cents": round(error_cents, 1),
        "overlap_ratio": round(ov_ratio, 3),
    }


def _independence_evidence(
    cand: NoteCandidate, other: NoteCandidate, params: OptimizerParams
) -> dict:
    """独立性三证据 — 每项达标都指向'该候选拥有自己的一生'(真实音符)。"""
    onset_dev = abs(cand.onset - other.onset)
    dur_ratio = cand.duration / max(other.duration, 1e-6)
    amp_ratio = cand.confidence / max(other.confidence, 1e-6)
    return {
        "onset_dev_sec": round(onset_dev, 4),
        "dur_ratio": round(dur_ratio, 3),
        "amp_ratio": round(amp_ratio, 3),
        "onset_independent": onset_dev > params.indep_onset_sec,
        "dur_independent": dur_ratio >= params.indep_dur_ratio,
        "amp_independent": amp_ratio >= params.indep_amp_ratio,
    }


def _dedup_duplicates(
    events: list[NoteCandidate], params: OptimizerParams
) -> tuple[list[NoteCandidate], dict]:
    """同音重复事件去重(P0 评审 §三.4): 同 pitch + 区间重叠 ≥ 较短者的
    dedup_overlap_ratio + 起音间隔 < dedup_onset_gap_sec → 重复事件,
    保留强度代理较高者。真实重复演奏(间隔较大)不受影响。"""
    by_pitch: dict[int, list[NoteCandidate]] = {}
    for e in events:
        by_pitch.setdefault(e.pitch, []).append(e)
    drop_ids: set[int] = set()
    n_duplicates = 0
    for pitch, group in by_pitch.items():
        if len(group) < 2:
            continue
        group = sorted(group, key=lambda x: -x.confidence)
        survivors: list[NoteCandidate] = []
        for cand in group:
            dup_of = None
            for s in survivors:
                ov = _overlap_len(cand.onset, cand.offset, s.onset, s.offset)
                shorter = min(cand.duration, s.duration)
                if (shorter > 0
                        and ov / max(shorter, 1e-6) >= params.dedup_overlap_ratio
                        and abs(cand.onset - s.onset) < params.dedup_onset_gap_sec):
                    dup_of = s
                    break
            if dup_of is None:
                survivors.append(cand)
            else:
                drop_ids.add(id(cand))
                n_duplicates += 1
    kept = [e for e in events if id(e) not in drop_ids]
    return kept, {"n_duplicate_events_removed": n_duplicates}


def structured_optimize(
    events: list[NoteCandidate],
    instrument: str = "piano",
    params: OptimizerParams | None = None,
) -> tuple[list[NoteCandidate], list[NoteDecision]]:
    """结构化音符优化主入口(管线 D / V1.2)。

    instrument 记录进证据并决定默认模式; 单声部练习模式必须显式启用
    (小提琴可双音/和弦 — 不是物理硬约束)。
    """
    params = params or OptimizerParams()

    # 第一步: 同音重复事件去重
    deduped, dedup_info = _dedup_duplicates(events, params)

    decisions: list[NoteDecision] = []
    kept: list[NoteCandidate] = []

    for cand in deduped:
        others = [e for e in deduped if e is not cand]
        relation = None
        for other in others:
            rel = _harmonic_relation(cand, other, params)
            if rel is not None:
                relation = rel
                break
        if relation is None:
            kept.append(cand)
            decisions.append(NoteDecision(
                cand.pitch, cand.onset, cand.offset, True,
                "no harmonic relation — independent fundamental",
                {"direction": None, "instrument": instrument}))
            continue

        other = relation["other"]
        ev = _independence_evidence(cand, other, params)
        ev["instrument"] = instrument
        ev["direction"] = relation["direction"]
        ev["k"] = relation["k"]
        ev["error_cents"] = relation["error_cents"]
        indep_votes = sum(1 for key in
                          ("onset_independent", "dur_independent", "amp_independent")
                          if ev[key])
        if indep_votes < 2:
            decisions.append(NoteDecision(
                cand.pitch, cand.onset, cand.offset, False,
                (f"{relation['direction']} ghost: related to pitch "
                 f"{other.pitch} (x{relation['k']}), independence {indep_votes}/3"),
                ev))
        else:
            kept.append(cand)
            decisions.append(NoteDecision(
                cand.pitch, cand.onset, cand.offset, True,
                f"harmonic relation exists but independence {indep_votes}/3 — kept",
                ev))

    # 显式单声部练习模式(用户选择项, 非物理约束)
    if params.monophonic:
        kept = _enforce_monophonic(kept, decisions)
    return kept, decisions


def _enforce_monophonic(
    kept: list[NoteCandidate], decisions: list[NoteDecision]
) -> list[NoteCandidate]:
    """显式单声部练习模式: 强重叠音符保留强度代理最高者(用户选择项)。"""
    drop_ids: set[int] = set()
    for i, a in enumerate(kept):
        for j in range(i + 1, len(kept)):
            b = kept[j]
            ov = _overlap_len(a.onset, a.offset, b.onset, b.offset)
            if ov > 0.5 * min(a.duration, b.duration):
                drop_ids.add(id(b if a.confidence >= b.confidence else a))
    if not drop_ids:
        return kept
    final = [n for n in kept if id(n) not in drop_ids]
    final_keys = {(n.pitch, round(n.onset, 4), round(n.offset, 4)) for n in final}
    for d in decisions:
        if d.kept and (d.pitch, round(d.onset, 4), round(d.offset, 4)) not in final_keys:
            d.kept = False
            d.reason += "; explicit monophonic practice mode"
    return final


# ---------------------------------------------------------------------------
# 四条对比管线(A/B/C/D) — 统一输入输出
# ---------------------------------------------------------------------------

def pipeline_raw(events, instrument="piano", params=None):
    """A. Raw Basic Pitch — 原样输出。"""
    return list(events), [
        NoteDecision(e.pitch, e.onset, e.offset, True, "raw passthrough")
        for e in events
    ]


def pipeline_confidence_threshold(events, instrument="piano", params=None):
    """B. 固定置信度阈值 0.3(BP amplitude 为未校准强度代理, 仅作对照)。"""
    kept = [e for e in events if e.confidence >= 0.3]
    kept_ids = {id(e) for e in kept}
    return kept, [
        NoteDecision(e.pitch, e.onset, e.offset, id(e) in kept_ids,
                     "amplitude proxy >= 0.3" if id(e) in kept_ids
                     else "amplitude proxy < 0.3")
        for e in events
    ]


def pipeline_naive_harmonic_filter(events, instrument="piano", params=None):
    """C. 朴素谐波过滤(双向对称版) — 有整数比关联即删, 无独立性证据检查。

    该基线的存在价值 = 量化"误删真实八度和弦/复音"的代价(评审反例要求)。
    """
    p = params or OptimizerParams()
    kept: list[NoteCandidate] = []
    decisions: list[NoteDecision] = []
    for cand in events:
        others = [e for e in events if e is not cand]
        related = None
        for other in others:
            rel = _harmonic_relation(cand, other, p)
            if rel is not None:
                related = rel
                break
        if related is not None:
            decisions.append(NoteDecision(
                cand.pitch, cand.onset, cand.offset, False,
                f"naive: {related['direction']} of {related['other'].pitch} "
                f"(x{related['k']})", {}))
        else:
            kept.append(cand)
            decisions.append(NoteDecision(
                cand.pitch, cand.onset, cand.offset, True, "no harmonic relation", {}))
    return kept, decisions


def pipeline_confidence_threshold_tuned(events, instrument="piano", params=None):
    """B' 调优置信度阈值 — 阈值经 VALIDATION 选定后冻结(管线 B 的强化对照)。"""
    threshold = 0.25  # VALIDATION 集选定; LOCKED TEST 上冻结
    kept = [e for e in events if e.confidence >= threshold]
    kept_ids = {id(e) for e in kept}
    return kept, [
        NoteDecision(e.pitch, e.onset, e.offset, id(e) in kept_ids,
                     f"amplitude proxy >= {threshold}" if id(e) in kept_ids
                     else f"amplitude proxy < {threshold}")
        for e in events
    ]


PIPELINES = {
    "A_raw": pipeline_raw,
    "B_conf_threshold": pipeline_confidence_threshold,
    "B_conf_tuned": pipeline_confidence_threshold_tuned,
    "C_naive_harmonic": pipeline_naive_harmonic_filter,
    "D_structured": structured_optimize,
}
