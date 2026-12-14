"""ViolinSense-Transcribe 结构化音符优化器(V1.2.1: 确定性关系图版)。

V1.2.1 修复(评审 §二, 外部反例执行实证):
  1. **排列不变性**: V1.2 对每个候选取"第一个谐波关联"后 break — 关联顺序
     依赖输入排列, 同一音乐输入不同列表顺序产生不同结果。V1.2.1 构建**完整
     候选关系图**(所有 pair), 聚合按确定性键(重叠占比降序 → k 升序 → 关联音
     音高升序)选择, 与输入排列无关; 附置换不变性单元测试锁定。
  2. **决策完整性**: 每个输入事件分配稳定 note_id, 恰好一条 NoteDecision
     (含被去重事件 — 拒绝原因明确), 决策与输出一一对应; 原始候选不被原地修改。
  3. 同音快速重复演奏(起音间隔 ≥ dedup_onset_gap_sec)不会被错误合并。

V1.2 已修并保留: 双向谐波(先 abs 再方向)、cents 容差、独立性三证据投票、
BP amplitude = 未校准强度代理、monophonic = 显式练习模式。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class NoteCandidate:
    """统一候选音符表示。note_id 由构造时的输入顺序决定(稳定)。"""
    pitch: int
    onset: float
    offset: float
    confidence: float = 1.0
    note_id: str = ""

    @property
    def duration(self) -> float:
        return max(0.0, self.offset - self.onset)


def with_stable_ids(events: list[NoteCandidate]) -> list[NoteCandidate]:
    """为事件分配稳定 ID(按输入顺序); 返回新列表, 不原地修改。"""
    out = []
    for i, e in enumerate(events):
        out.append(NoteCandidate(e.pitch, e.onset, e.offset, e.confidence,
                                 f"c{i:04d}"))
    return out


@dataclass
class NoteDecision:
    note_id: str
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
    eps_onset: float = 0.03
    min_overlap_ratio: float = 0.8
    max_harmonic_error_cents: float = 25.0
    indep_onset_sec: float = 0.045
    indep_dur_ratio: float = 0.75
    indep_amp_ratio: float = 0.55
    dedup_onset_gap_sec: float = 0.05
    dedup_overlap_ratio: float = 0.5
    monophonic: bool = False                 # 显式启用的单声部练习模式
    threshold: float = 0.25                  # B_conf_tuned 阈值(VALIDATION 搜索选定)


def _overlap_len(a_s: float, a_e: float, b_s: float, b_e: float) -> float:
    return max(0.0, min(a_e, b_e) - max(a_s, b_s))


def _relation_between(
    cand: NoteCandidate, other: NoteCandidate, params: OptimizerParams
) -> dict | None:
    """cand 与 other 的谐波关系(对称判定, 方向记录)。

    subharmonic — cand 低于 other(cand 疑似 other 的 1/k 幻影)
    overtone    — cand 高于 other(cand 疑似 other 基频的 k 次泛音投影)
    幽灵音不早于其关联真音出现(两方向同判); 时值关联音 ≥ 幽灵音一半。
    """
    semis = abs(other.pitch - cand.pitch)
    if semis == 0:
        return None
    ratio = 2.0 ** (semis / 12.0)
    k = round(ratio)
    if k not in params.harmonic_ratios:
        return None
    error_cents = abs(1200.0 * math.log2(ratio / k))
    if error_cents > params.max_harmonic_error_cents:
        return None
    ov = _overlap_len(cand.onset, cand.offset, other.onset, other.offset)
    ov_ratio = ov / max(cand.duration, 1e-6)
    if ov_ratio < params.min_overlap_ratio:
        return None
    if cand.onset < other.onset - params.eps_onset:
        return None                          # 幽灵音不早于关联真音出现
    direction = "subharmonic" if other.pitch > cand.pitch else "overtone"
    return {
        "other_id": other.note_id,
        "other_pitch": other.pitch,
        "k": k,
        "direction": direction,
        "error_cents": round(error_cents, 1),
        "overlap_ratio": round(ov_ratio, 3),
    }


def _dedup_duplicates(
    events: list[NoteCandidate], params: OptimizerParams
) -> tuple[list[NoteCandidate], dict[str, NoteDecision]]:
    """同音重复事件去重: 同 pitch + 区间重叠 ≥ 较短者 dedup 比例 + 起音间隔
    < dedup_onset_gap_sec → 重复; 保留强度代理较高者。**被去重事件也有
    完整决策记录**(P0 评审 §二.2)。"""
    decisions: dict[str, NoteDecision] = {}
    by_pitch: dict[int, list[NoteCandidate]] = {}
    for e in events:
        by_pitch.setdefault(e.pitch, []).append(e)
    kept_ids: set[str] = set()
    n_dupes = 0
    for pitch, group in by_pitch.items():
        if len(group) == 1:
            kept_ids.add(group[0].note_id)
            continue
        ordered = sorted(group, key=lambda x: (-x.confidence, x.note_id))
        survivors: list[NoteCandidate] = []
        for cand in ordered:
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
                kept_ids.add(cand.note_id)
            else:
                n_dupes += 1
                decisions[cand.note_id] = NoteDecision(
                    cand.note_id, cand.pitch, cand.onset, cand.offset, False,
                    f"duplicate of {dup_of.note_id} (same pitch, overlapping onset)",
                    {"kept_confidence": dup_of.confidence,
                     "dropped_confidence": cand.confidence})
    kept = [e for e in events if e.note_id in kept_ids]
    return kept, decisions


def _build_relation_graph(
    events: list[NoteCandidate], params: OptimizerParams
) -> dict[str, list[dict]]:
    """完整候选关系图: 每对(n²/2)判定一次, 按 note_id 对排序保证确定性。"""
    graph: dict[str, list[dict]] = {}
    ordered = sorted(events, key=lambda e: (e.pitch, e.note_id))
    for i, cand in enumerate(ordered):
        for other in ordered[i + 1:]:
            rel = _relation_between(cand, other, params)
            if rel is None:
                continue
            rel = dict(rel)
            rel["cand_id"] = cand.note_id
            graph.setdefault(cand.note_id, []).append(rel)
            rev = dict(rel)
            rev["cand_id"] = other.note_id
            # 反向视角: same relation from the other endpoint
            graph.setdefault(other.note_id, []).append(rev)
    return graph


def _strongest_relation(
    relations: list[dict], params: OptimizerParams
) -> dict | None:
    """确定性聚合: 按 (overlap_ratio 降序, |k| 升序, other_pitch 升序,
    other_id 升序) 排序取最强 — 与输入排列无关(评审 §二.1 修复)。"""
    if not relations:
        return None
    return sorted(
        relations,
        key=lambda r: (-r["overlap_ratio"], abs(r["k"]),
                       r["other_pitch"], r["other_id"]),
    )[0]


def _dedup_duplicates(
    events: list[NoteCandidate], params: OptimizerParams
) -> tuple[list[NoteCandidate], dict[str, NoteDecision]]:
    """同音重复事件去重: 同 pitch + 区间重叠 ≥ 较短者 dedup 比例 + 起音间隔
    < dedup_onset_gap_sec → 重复; 保留强度代理较高者。**被去重事件也有
    完整决策记录**(P0 评审 §二.2)。"""
    decisions: dict[str, NoteDecision] = {}
    by_pitch: dict[int, list[NoteCandidate]] = {}
    for e in events:
        by_pitch.setdefault(e.pitch, []).append(e)
    kept_ids: set[str] = set()
    n_dupes = 0
    for pitch, group in by_pitch.items():
        if len(group) == 1:
            kept_ids.add(group[0].note_id)
            continue
        ordered = sorted(group, key=lambda x: (-x.confidence, x.note_id))
        survivors: list[NoteCandidate] = []
        for cand in ordered:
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
                kept_ids.add(cand.note_id)
            else:
                n_dupes += 1
                decisions[cand.note_id] = NoteDecision(
                    cand.note_id, cand.pitch, cand.onset, cand.offset, False,
                    f"duplicate of {dup_of.note_id} (same pitch, overlapping onset)",
                    {"kept_confidence": dup_of.confidence,
                     "dropped_confidence": cand.confidence})
    kept = [e for e in events if e.note_id in kept_ids]
    return kept, decisions


def _build_relation_graph(
    events: list[NoteCandidate], params: OptimizerParams
) -> dict[str, list[dict]]:
    """完整候选关系图: 每对(n²/2)判定一次, 按 note_id 对排序保证确定性。"""
    graph: dict[str, list[dict]] = {}
    ordered = sorted(events, key=lambda e: (e.pitch, e.note_id))
    for i, cand in enumerate(ordered):
        for other in ordered[i + 1:]:
            rel = _relation_between(cand, other, params)
            if rel is None:
                continue
            rel = dict(rel)
            rel["cand_id"] = cand.note_id
            graph.setdefault(cand.note_id, []).append(rel)
            rev = dict(rel)
            rev["cand_id"] = other.note_id
            # 反向视角: same relation from the other endpoint
            graph.setdefault(other.note_id, []).append(rev)
    return graph


def _strongest_relation(
    relations: list[dict], params: OptimizerParams
) -> dict | None:
    """确定性聚合: 按 (overlap_ratio 降序, |k| 升序, other_pitch 升序,
    other_id 升序) 排序取最强 — 与输入排列无关(评审 §二.1 修复)。"""
    if not relations:
        return None
    return sorted(
        relations,
        key=lambda r: (-r["overlap_ratio"], abs(r["k"]),
                       r["other_pitch"], r["other_id"]),
    )[0]


def _independence_evidence(
    cand: NoteCandidate, rel: dict, params: OptimizerParams
) -> dict:
    """独立性三证据 — 每项达标都指向'该候选拥有自己的一生'。"""
    other = rel  # rel 携带 other_pitch; 时值/振幅需要完整对象 — 由调用方注入
    raise NotImplementedError


def structured_optimize(
    events: list[NoteCandidate],
    instrument: str = "piano",
    params: OptimizerParams | None = None,
) -> tuple[list[NoteCandidate], list[NoteDecision]]:
    """结构化音符优化主入口(V1.2.1 确定性关系图版)。"""
    params = params or OptimizerParams()
    events = with_stable_ids(events)

    # 第一步: 同音重复去重(被去重事件获得拒绝决策)
    deduped, dedup_decisions = _dedup_duplicates(events, params)

    # 第二步: 完整关系图 + 确定性聚合
    graph = _build_relation_graph(deduped, params)

    by_id = {e.note_id: e for e in deduped}
    decisions: dict[str, NoteDecision] = dict(dedup_decisions)
    kept_ids: set[str] = set()

    for e in deduped:
        if e.note_id in decisions:      # 已被去重决策覆盖
            continue
        rels = graph.get(e.note_id, [])
        rel = _strongest_relation(rels, params)
        if rel is None:
            kept_ids.add(e.note_id)
            decisions[e.note_id] = NoteDecision(
                e.note_id, e.pitch, e.onset, e.offset, True,
                "no harmonic relation — independent fundamental",
                {"direction": None, "instrument": instrument})
            continue

        other = by_id[rel["other_id"]]
        onset_dev = abs(e.onset - other.onset)
        dur_ratio = e.duration / max(other.duration, 1e-6)
        amp_ratio = e.confidence / max(other.confidence, 1e-6)
        evidence = {
            "direction": rel["direction"],
            "k": rel["k"],
            "error_cents": rel["error_cents"],
            "overlap_ratio": rel["overlap_ratio"],
            "related_to": rel["other_id"],
            "onset_dev_sec": round(onset_dev, 4),
            "dur_ratio": round(dur_ratio, 3),
            "amp_ratio": round(amp_ratio, 3),
            "onset_independent": onset_dev > params.indep_onset_sec,
            "dur_independent": dur_ratio >= params.indep_dur_ratio,
            "amp_independent": amp_ratio >= params.indep_amp_ratio,
            "instrument": instrument,
        }
        votes = sum(1 for key in ("onset_independent", "dur_independent",
                                  "amp_independent") if evidence[key])
        if votes < 2:
            decisions[e.note_id] = NoteDecision(
                e.note_id, e.pitch, e.onset, e.offset, False,
                (f"{rel['direction']} ghost: related to pitch "
                 f"{rel['other_pitch']} (x{rel['k']}), independence {votes}/3"),
                evidence)
        else:
            kept_ids.add(e.note_id)
            decisions[e.note_id] = NoteDecision(
                e.note_id, e.pitch, e.onset, e.offset, True,
                f"harmonic relation exists but independence {votes}/3 — kept",
                evidence)

    # 显式单声部练习模式(用户选择项)
    if params.monophonic:
        kept_ids = _apply_monophonic(deduped, kept_ids, params)

    final = [e for e in events if e.note_id in kept_ids]
    # 决策与最终输出一致: 不在 kept 中的决策标记 kept=False(P0 评审 §二.2)
    for d in decisions.values():
        d.kept = d.note_id in kept_ids
    ordered_final = [e for e in events if e.note_id in kept_ids]
    return ordered_final, [decisions[e.note_id] for e in events
                           if e.note_id in decisions]


def _apply_monophonic(
    deduped: list[NoteCandidate], kept_ids: set[str], params: OptimizerParams
) -> set[str]:
    """显式单声部练习模式: 强重叠保留音中保留强度代理最高者(用户选择项)。"""
    kept = [e for e in deduped if e.note_id in kept_ids]
    drop_ids: set[str] = set()
    for i, a in enumerate(kept):
        for j in range(i + 1, len(kept)):
            b = kept[j]
            ov = _overlap_len(a.onset, a.offset, b.onset, b.offset)
            if ov > 0.5 * min(a.duration, b.duration):
                drop_ids.add(b.note_id if a.confidence >= b.confidence
                             else a.note_id)
    return kept_ids - drop_ids


# ---------------------------------------------------------------------------
# 对比管线(A/B/C 系列) — 统一签名, 全部走稳定 ID + 完整决策
# ---------------------------------------------------------------------------

def _passthrough_with_ids(events):
    out = with_stable_ids(events)
    return out, [NoteDecision(e.note_id, e.pitch, e.onset, e.offset, True,
                              "raw passthrough") for e in out]


def pipeline_raw(events, instrument="piano", params=None):
    """A. Raw Basic Pitch — 原样输出(带稳定 ID 与完整决策)。"""
    return _passthrough_with_ids(events)


def pipeline_confidence_threshold(events, instrument="piano", params=None):
    """B. 固定置信度阈值 0.3(未校准强度代理, 仅作对照)。"""
    out = with_stable_ids(events)
    kept = [e for e in out if e.confidence >= 0.3]
    kept_ids = {e.note_id for e in kept}
    return kept, [NoteDecision(e.note_id, e.pitch, e.onset, e.offset,
                               e.note_id in kept_ids,
                               "amplitude proxy >= 0.3" if e.note_id in kept_ids
                               else "amplitude proxy < 0.3") for e in out]


def pipeline_confidence_threshold_tuned(events, instrument="piano", params=None):
    """B'. 调优置信度阈值 — threshold 由 VALIDATION 搜索函数选定后注入。"""
    threshold = params.threshold if (params and getattr(params, "threshold", None)) else 0.25
    out = with_stable_ids(events)
    kept = [e for e in out if e.confidence >= threshold]
    kept_ids = {e.note_id for e in kept}
    return kept, [NoteDecision(e.note_id, e.pitch, e.onset, e.offset,
                               e.note_id in kept_ids,
                               f"amplitude proxy >= {threshold}" if e.note_id in kept_ids
                               else f"amplitude proxy < {threshold}") for e in out]


def pipeline_naive_harmonic_filter(events, instrument="piano", params=None):
    """C. 朴素谐波过滤(双向) — 有整数比关联即删, 无独立性检查(失败模式对照)。"""
    p = params or OptimizerParams()
    out = with_stable_ids(events)
    graph = _build_relation_graph(out, p)
    kept, decisions = [], []
    for e in out:
        rel = _strongest_relation(graph.get(e.note_id, []), p)
        if rel is not None:
            decisions.append(NoteDecision(
                e.note_id, e.pitch, e.onset, e.offset, False,
                f"naive: {rel['direction']} of {rel['other_pitch']} (x{rel['k']})"))
        else:
            kept.append(e)
            decisions.append(NoteDecision(
                e.note_id, e.pitch, e.onset, e.offset, True,
                "no harmonic relation"))
    return kept, decisions


def pipeline_dedup_only(events, instrument="piano", params=None):
    """E1. 仅同音去重 — 隔离去重的独立贡献(公平对照系列)。"""
    p = params or OptimizerParams()
    out = with_stable_ids(events)
    deduped, decisions = _dedup_duplicates(out, p)
    for e in out:
        if e.note_id not in decisions:
            decisions[e.note_id] = NoteDecision(
                e.note_id, e.pitch, e.onset, e.offset, True, "kept (dedup-only)")
    return deduped, [decisions[e.note_id] for e in out if e.note_id in decisions]


PIPELINES = {
    "A_raw": pipeline_raw,
    "B_conf_threshold": pipeline_confidence_threshold,
    "B_conf_tuned": pipeline_confidence_threshold_tuned,
    "C_naive_harmonic": pipeline_naive_harmonic_filter,
    "E1_dedup_only": pipeline_dedup_only,
    "D_structured": structured_optimize,
}
