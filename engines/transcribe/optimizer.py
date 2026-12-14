"""ViolinSense-Transcribe v1 — 结构化音符优化器(非学习, 可解释)。

科学问题: 神经 AMT(Basic Pitch 等)输出中的谐波误检(以基频的 1/2、1/3 等
形式出现的幽灵音)如何在不误删真实八度和弦/复音的前提下被剔除?

方法(V1, 无学习): 对时间重叠的候选音符构建谐波关系图, 为每个候选计算
"基频独立性证据"(自有的起音偏移、时长占比、振幅比), 仅当
  (a) 候选是某更长更响候选的整数比谐波子音, 且
  (b) 其独立性证据低于阈值
时拒绝; 拒绝决策逐音可解释(decisions 列表)。

硬约束(评审要求):
  - 不删除所有倍频关系音符 — 真实八度和弦凭独立性证据保留
  - 不对任何具体 MIDI 音高硬编码 — 全部基于关系结构
  - 超参数只在开发集上调, 测试集独立(benchmarks/transcribe_optimizer.py)

Note-level metrics: mir_eval.transcription (onset-window + offset-ratio).
"""
from __future__ import annotations

from dataclasses import dataclass, field

# 谐波子音判定: 父频/子频 恰为这些整数比 → 子音疑似父音的第 k 泛音镜像
_HARMONIC_RATIOS = (2.0, 3.0, 4.0, 6.0)
_EPS_ONSET = 0.03          # 起音一致性容差(秒) — 幽灵音通常与父音几乎同时起音
_MIN_OVERLAP_RATIO = 0.8   # 幽灵音时长至少 80% 落在父音区间内
# 独立性证据阈值(默认值; 开发集可调): 任何一项达标即视为"有自己的一生"
_INDEP_ONSET_MS = 0.045    # 起音偏离父音 > 45ms → 独立起音证据
_INDEP_DUR_RATIO = 0.75    # 时长 ≥ 父音 75% → 独立时值证据
_INDEP_AMP_RATIO = 0.55    # 振幅 ≥ 父音 55% → 独立强度证据


@dataclass
class NoteCandidate:
    """统一候选音符表示(来自 Basic Pitch note_events 或任何 AMT 输出)。

    confidence: AMT 置信度代理(Basic Pitch 的 amplitude ∈ [0,1])。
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
    """逐音可解释决策 — 每个候选为什么被保留/拒绝。"""
    pitch: int
    onset: float
    offset: float
    kept: bool
    reason: str
    evidence: dict = field(default_factory=dict)


@dataclass
class OptimizerParams:
    """结构化推理超参数 — 只允许在开发集上调; 测试集冻结使用。"""
    harmonic_ratios: tuple = _HARMONIC_RATIOS
    eps_onset: float = _EPS_ONSET
    min_overlap_ratio: float = _MIN_OVERLAP_RATIO
    indep_onset_sec: float = _INDEP_ONSET_MS
    indep_dur_ratio: float = _INDEP_DUR_RATIO
    indep_amp_ratio: float = _INDEP_AMP_RATIO
    min_confidence: float = 0.0   # 管线 B 单独使用; 结构化推理不靠裸阈值
    # 乐器条件化: 单音乐器(violin)允许更强的单声线约束; 复音乐器(piano/guitar)
    # 保守 — 保留证据不足时的默认(拒绝)仅当谐波+时序证据同时成立。
    monophonic: bool = False


def _overlap_len(a_s: float, a_e: float, b_s: float, b_e: float) -> float:
    return max(0.0, min(a_e, b_e) - max(a_s, b_s))


def _harmonic_parent(
    cand: NoteCandidate, others: list[NoteCandidate], params: OptimizerParams
) -> tuple[NoteCandidate, float, int] | None:
    """寻找 cand 的最强谐波关联音(v1.1 对称版)。

    BP 的幽灵音有两个方向:
      - subharmonic 幽灵: cand 低于其真音(如 48 对三和弦 60/64/67) —
        cand.pitch × k ≈ other.pitch
      - overtone 幽灵: cand 高于其真音(如 84=C6 对 C5=72) —
        other.pitch × k ≈ cand.pitch
    父音(被怀疑的真音)更长、更响; overtone 方向要求父音起音不晚于 cand;
    subharmonic 方向要求 cand 起音不早于父音(幽灵随真音出现)。
    返回 (关联音, cand 与其重叠时长占比, 倍数) 或 None。
    """
    best: tuple[NoteCandidate, float, int] | None = None
    for other in others:
        if other is cand:
            continue
        # 谐波比按频率算: ratio_hz = 2^(ΔMIDI/12)(等律偏差 1% 容差)
        ratio_hz = 2.0 ** ((other.pitch - cand.pitch) / 12.0)
        k = round(ratio_hz)
        if k not in params.harmonic_ratios:
            continue
        if abs(ratio_hz - k) > 0.01:
            continue
        ov = _overlap_len(cand.onset, cand.offset, other.onset, other.offset)
        ov_ratio = ov / max(cand.duration, 1e-6)
        if ov_ratio < params.min_overlap_ratio:
            continue
        if ratio_hz > 1.0:
            # other 是候选的 subharmonic 真音: 真音起音应不晚于幽灵音
            if other.onset > cand.onset + params.eps_onset:
                continue
        else:
            # other 是候选的 overtone 真音: 幽灵音起音应不早于真音
            if cand.onset > other.onset + params.eps_onset:
                continue
        if other.duration < cand.duration * 0.5:
            continue                       # 真音至少有幽灵音一半的时值
        if best is None or other.duration > best[0].duration:
            best = (other, ov_ratio, k)
    return best


def _independence_evidence(
    cand: NoteCandidate, parent: NoteCandidate, params: OptimizerParams
) -> dict:
    """基频独立性证据 — 每一项达标都指向'这是一个真实音符'。"""
    onset_dev = abs(cand.onset - parent.onset)
    dur_ratio = cand.duration / max(parent.duration, 1e-6)
    amp_ratio = cand.confidence / max(parent.confidence, 1e-6)
    return {
        "onset_dev_sec": round(onset_dev, 4),
        "dur_ratio": round(dur_ratio, 3),
        "amp_ratio": round(amp_ratio, 3),
        "onset_independent": onset_dev > params.indep_onset_sec,
        "dur_independent": dur_ratio >= params.indep_dur_ratio,
        "amp_independent": amp_ratio >= params.indep_amp_ratio,
    }


def structured_optimize(
    events: list[NoteCandidate],
    instrument: str = "piano",
    params: OptimizerParams | None = None,
) -> tuple[list[NoteCandidate], list[NoteDecision]]:
    """结构化音符优化主入口(管线 D)。

    返回 (保留的音符, 逐音决策)。单音乐器追加单声线约束:
    时间强重叠的同质候选中只保留振幅最高者(小提琴物理上一次只能拉一根弦)。
    """
    params = params or OptimizerParams()
    p = params
    decisions: list[NoteDecision] = []
    kept: list[NoteCandidate] = []

    for cand in events:
        parent = _harmonic_parent(cand, [e for e in events if e is not cand], p)
        if parent is None:
            kept.append(cand)
            decisions.append(NoteDecision(
                cand.pitch, cand.onset, cand.offset, True,
                "no harmonic parent — independent fundamental",
                {"k": None}))
            continue

        parent_cand, ov_ratio, k = parent
        ev = _independence_evidence(cand, parent_cand, p)
        indep_votes = sum(1 for key in
                          ("onset_independent", "dur_independent", "amp_independent")
                          if ev[key])
        # 拒绝条件(全部成立): 谐波父子关系成立 且 独立性证据 < 2 票
        # 真实八度和弦通常拿到 2–3 票(独立起音/独立时值/相当振幅)→ 保留。
        if indep_votes < 2:
            kept_note = False
            reason = (f"harmonic ghost: parent pitch {parent_cand.pitch} "
                      f"(x{k}), overlap {ov_ratio:.2f}, independence {indep_votes}/3")
        else:
            kept_note = True
            reason = f"harmonic relation exists but independence {indep_votes}/3 — real note kept"

        if kept_note:
            kept.append(cand)
        decisions.append(NoteDecision(
            cand.pitch, cand.onset, cand.offset, kept_note, reason, ev))

    # 同音去重(P2-A v1.1): BP 会输出同音高的重叠事件; 保留置信度最高者
    dedup: dict[tuple, NoteCandidate] = {}
    for n in sorted(kept, key=lambda x: -x.confidence):
        key = (n.pitch, round(n.onset, 1))  # 0.1s 粒度的同音去重
        if key not in dedup:
            dedup[key] = n
    kept = list(dedup.values())

    # 乐器条件化: 单音乐器的单声线约束(强重叠的保留音中取最强)
    if p.monophonic:
        kept = _enforce_monophonic(kept, decisions)
    return kept, decisions


def _enforce_monophonic(
    kept: list[NoteCandidate], decisions: list[NoteDecision]
) -> list[NoteCandidate]:
    """单声线约束: 时间重叠 > 50% 的音符对中, 丢弃振幅较低者(小提琴物理约束)。

    决策表以对象身份同步 — 被丢弃音符的决策项标记为未保留, 保持可解释性。
    """
    drop_ids: set[int] = set()
    for i, a in enumerate(kept):
        for j in range(i + 1, len(kept)):
            b = kept[j]
            ov = _overlap_len(a.onset, a.offset, b.onset, b.offset)
            if ov > 0.5 * min(a.duration, b.duration):
                loser = b if a.confidence >= b.confidence else a
                drop_ids.add(id(loser))
    if not drop_ids:
        return kept
    final = [n for n in kept if id(n) not in drop_ids]
    final_ids = {id(n) for n in final}
    # 决策表同步: 按元组键精确匹配被丢弃音符, 保持逐音可解释
    final_keys = {(n.pitch, round(n.onset, 4), round(n.offset, 4)) for n in final}
    for d in decisions:
        if d.kept and (d.pitch, round(d.onset, 4), round(d.offset, 4)) not in final_keys:
            d.kept = False
            d.reason += "; monophonic constraint (violin)"
    return final


# ---------------------------------------------------------------------------
# 四条对比管线(A/B/C/D) — 统一输入输出, 供 benchmark 使用
# ---------------------------------------------------------------------------

def pipeline_raw(events: list[NoteCandidate], instrument: str = "piano",
                 params: OptimizerParams | None = None):
    """A. Raw Basic Pitch — 原样输出。"""
    return list(events), [
        NoteDecision(e.pitch, e.onset, e.offset, True, "raw passthrough")
        for e in events
    ]


def pipeline_confidence_threshold(events: list[NoteCandidate], instrument: str = "piano",
                                  params: OptimizerParams | None = None):
    """B. 置信度阈值(默认 0.3 — 仅管线 B 使用, 与结构化无关)。"""
    p = params or OptimizerParams()
    kept = [e for e in events if e.confidence >= p.min_confidence + 0.3]
    return kept, [
        NoteDecision(e.pitch, e.onset, e.offset, e in kept,
                     "confidence >= 0.3" if e in kept else "confidence < 0.3")
        for e in events
    ]


def pipeline_naive_harmonic_filter(events: list[NoteCandidate], instrument: str = "piano",
                                   params: OptimizerParams | None = None):
    """C. 朴素谐波过滤 — 删除一切与更强候选成整数比的低音(已知会误删真实八度)。

    这个基线的存在就是为了量化'误删真实八度和弦'的代价(评审 §四 反例要求)。
    """
    p = params or OptimizerParams()
    kept: list[NoteCandidate] = []
    decisions: list[NoteDecision] = []
    for cand in events:
        parent = _harmonic_parent(cand, [e for e in events if e is not cand], p)
        if parent is not None:
            decisions.append(NoteDecision(
                cand.pitch, cand.onset, cand.offset, False,
                f"naive: harmonic of {parent[0].pitch} (x{parent[2]})", {}))
        else:
            kept.append(cand)
            decisions.append(NoteDecision(
                cand.pitch, cand.onset, cand.offset, True, "no harmonic parent", {}))
    return kept, decisions


PIPELINES = {
    "A_raw": pipeline_raw,
    "B_conf_threshold": pipeline_confidence_threshold,
    "C_naive_harmonic": pipeline_naive_harmonic_filter,
    "D_structured": structured_optimize,
}
