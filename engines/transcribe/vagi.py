"""VAGI — ViolinSense Acoustic Graph Inference(谐波竞争下的结构化音符联合推断)。

Workflow VS-Transcribe (V1.0 Round 5, Agent U). 诚实能力契约:

  [证据标签: Locally tested — sbatch 计算节点, 真实音频证据层]
  - 输入: 多转录模型候选音符(Basic Pitch / Transkun 真实推理输出)+ 真实音频。
  - 输出: 联合推断后的音符集 + 每个候选的可解释证据 + 保留音符的置信度。
  - 不改写上游引擎、不伪造候选; 引擎不可用时如实 BLOCKED。

数学模型 / Mathematical model
=============================

记号: 合并后的候选节点 i, 基频 f_i(midi_to_hz), 时间跨度 [o_i, d_i]。
音频经 STFT 得幅度谱 s_t(帧 t, 频率 bin 向量), 帧中心时间 t。

1) 谐波模板 / Harmonic template
   a_i(f) = Σ_{k=1..K} k^{-α} · exp(-0.5 · (cents(f, k·f_i) / σ_c)^2)
   仅在 |cents| ≤ 2σ_c 的 bin 上非零(support)。K=max_harmonic, α=template_alpha,
   σ_c=tol_cents。

2) 非负联合拟合 / Joint NNLS(逐帧, 只用该帧自己的谱 — 无时间因果泄漏)
   ŵ(t) = argmin_{w ≥ 0} ‖A w − s_t‖₂²   (scipy.optimize.nnls)
   A 的列 = 各活跃候选节点的谐波模板向量(bin 轴), 取全体节点 support 的并集。

3) 能量归属与残差 / Energy attribution & residual(逐帧)
   e_i(t) = ŵ_i(t)² ‖A_:,i‖₂²            (节点 i 的谱能量归属)
   R(t)   = ‖s_t − A ŵ(t)‖₂² / ‖s_t‖₂²   (局部声学残差比例)

4) 节点证据聚合(仅取帧中心 ∈ [o_i, d_i] 的帧 — 严格因果)
   fit_i  = Σ_{t∈T_i} e_i(t) / Σ_{t∈T_i} ‖s_t‖₂²      (拟合能量占比)
   res_i  = mean_{t∈T_i} R(t)                          (残差能量比例)
   pers_i = |{t∈T_i : ŵ_i(t) ≥ act_frac·max_j ŵ_j(t)}| / |T_i|  (激活持续性)

5) 谐波关系图 / Harmonic graph
   边(i→j, 倍频 k): k=round(f_j/f_i) ∈ [2,K] 且 |cents(f_j, k·f_i)| ≤ σ_c
   且时间重叠 overlap(i,j) ≥ overlap_frac → j 可能是 i 的谐波伪影(竞争边),
   同时也是 i 的谐波支持(支持计数)。
   同音高/近半音重叠候选在合并阶段已聚类(跨模型一致性在节点内计数)。

6) 联合评分 / Joint score(权重在 DEV 集冻结, 见 benchmarks/vagi_benchmark.py)
   S_i = w_fit · min(1, fit_i/fit_target)
       + w_res · (1 − min(1, res_i/residual_target))
       + w_vote · vote_i                vote_i = |models(i)| / |M_active|
       + w_cont · pers_i
       + w_range · rg_i                 rg_i ∈ {1(音域内), 0(音域外软先验)}
       − w_comp · comp_i                comp_i = max_{父谐波 i'} overlap(i',i)
                                                  · exp(−(Δonset/align_scale)²)

   保留判据 / decision: S_i ≥ tau **且** fit_i ≥ min_fit_share(声学地板,
   对所有音高一致 — 不是"按八度删"的固定规则; 八度音符若自身拟合能量充分、
   跨模型有票, 照样保留)。

诚实边界 / Honest boundary
==========================
  - VAGI 是结构化联合推断(声学证据 + 图结构先验的组合目标函数), 不是
    启发式过滤; 不存在"删除所有八度/弱音符"的固定规则(PI 明令禁止)。
  - 八度/谐波歧义物理上不可完全分辨(倍频音的基频就是低音的 k 次谐波);
    VAGI 用能量归属、起始对齐、跨模型票数做联合裁决, 残余错误如实报告。
  - 权重只允许在 DEV 集调; TEST 集只跑一次冻结协议。
  - 置信度是启发式映射(见 confidence()), 未做概率校准承诺; calibration_table
    仅输出 DEV 上的分箱可靠性表(小样本, 不外推)。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

ENGINE_ID = "vagi"
DISPLAY_NAME = "ViolinSense Acoustic Graph Inference"

# 候选合并容差: 同音高且 onset 差 ≤ 50ms(评测协议同级)视为同一音符的跨模型候选
_MERGE_ONSET_TOL_SEC = 0.05
# 激活持续性: 帧内激活量 ≥ 最大节点的该比例才计为"活跃帧"
_ACT_FRAC = 0.05
# 声学地板(可配置): fit 能量占比低于此值且无全额跨模型票 → 不保留
_MIN_FIT_SHARE_FLOOR = 0.005


def midi_to_hz(midi: float) -> float:
    """MIDI → Hz(与 engines/transcribe/metrics.py 同公式, 单一来源原则下的
    局部镜像; 引擎内部只用标量版)。"""
    return 440.0 * 2.0 ** ((float(midi) - 69.0) / 12.0)


def cents_between(f1: float, f2: float) -> float:
    """两频率的音分差(|f1/f2| 比), 除零保护。Cents distance between f1 and f2."""
    if f1 <= 0 or f2 <= 0:
        return float("inf")
    return 1200.0 * float(np.log2(f1 / f2))


@dataclass
class VagiConfig:
    """VAGI 全部可调参数(权重仅在 DEV 集上选择后冻结; 消融开关在此)。

    All tunables live here; ablations are explicit switches, and DEV-frozen
    values must be recorded in the benchmark JSON (协议冻结可审计).
    """

    # --- STFT / 频谱 ---
    n_fft: int = 4096
    hop: int = 512

    # --- 谐波模板 ---
    max_harmonic: int = 6
    template_alpha: float = 0.8      # k^{-α} 谐波幅度衰减
    tol_cents: float = 35.0          # 谐波匹配音分容差(高斯 σ, support=±2σ)

    # --- 图结构 ---
    overlap_frac: float = 0.5        # 谐波边要求的最小时间重叠占比
    align_scale_sec: float = 0.10    # 起始对齐高斯尺度(伪影谐波通常同时起)

    # --- 目标函数权重(DEV 冻结) ---
    w_fit: float = 0.40
    w_res: float = 0.10
    w_vote: float = 0.20
    w_cont: float = 0.15
    w_comp: float = 0.15
    w_range: float = 0.10
    fit_target: float = 0.10         # fit_i ≥ 此占比得满权重(fit 项线性饱和)
    residual_target: float = 0.90    # res_i ≤ 此比例得满残差奖励
    tau: float = 0.45                # 保留阈值
    min_fit_share: float = _MIN_FIT_SHARE_FLOOR  # 声学地板(全音高一致)

    # --- 乐器条件约束(可选对照) ---
    instrument_range: tuple[int, int] | None = None  # e.g. 小提琴 (55, 100)

    # --- 候选来源(消融: 去跨模型融合) ---
    candidate_sources: tuple[str, ...] | None = None  # None = 全部来源

    # --- 消融开关 ---
    use_harmonic_fit: bool = True    # False: 去非负模板拟合(声学项归零)
    use_continuity: bool = True      # False: 去时间连续性项

    def with_ablations(self, *, harmonic_fit: bool | None = None,
                       continuity: bool | None = None) -> "VagiConfig":
        """返回消融配置副本(不改动自身 — 消融必须不污染主配置)。"""
        import copy

        c = copy.deepcopy(self)
        if harmonic_fit is not None:
            c.use_harmonic_fit = harmonic_fit
        if continuity is not None:
            c.use_continuity = continuity
        return c

    def as_dict(self) -> dict:
        d = dict(self.__dict__)
        if self.instrument_range is not None:
            d["instrument_range"] = list(self.instrument_range)
        if self.candidate_sources is not None:
            d["candidate_sources"] = list(self.candidate_sources)
        return d


@dataclass
class CandidateNote:
    """单个引擎的候选音符。Engine-provided candidate note."""

    model: str
    pitch_midi: int
    onset_sec: float
    offset_sec: float
    confidence: float = 0.5  # 引擎不提供时中性默认(Transkun MIDI 无置信度)

    def __post_init__(self) -> None:
        if self.offset_sec <= self.onset_sec:
            raise ValueError(
                f"candidate offset must exceed onset: {self.onset_sec} -> {self.offset_sec}")
        if not 0 <= self.pitch_midi <= 127:
            raise ValueError(f"pitch out of [0,127]: {self.pitch_midi}")


@dataclass
class VagiNode:
    """合并后的候选节点(跨模型聚类)。Merged cross-model candidate node."""

    node_id: int
    pitch_midi: int
    onset_sec: float
    offset_sec: float
    members: list[CandidateNote] = field(default_factory=list)

    @property
    def models(self) -> list[str]:
        """去重后的来源模型名(跨模型一致票数的基础)。Distinct model votes."""
        return sorted({m.model for m in self.members})

    @property
    def duration(self) -> float:
        return self.offset_sec - self.onset_sec


@dataclass
class VagiDecision:
    """单个节点的推断决策 + 可解释证据。Per-node decision with explanations."""

    node_id: int
    pitch_midi: int
    onset_sec: float
    offset_sec: float
    kept: bool
    score: float
    confidence: float
    terms: dict            # 各目标项 {fit, residual, vote, continuity, competition, range}
    evidence: dict         # 原始证据 {fit_energy_share, residual_energy_ratio, ...}
    reason: str            # 人读得懂的保留/删除理由(诚实解释)

    def as_note(self) -> dict:
        """评测协议事件字典(与 engines/transcribe/metrics.py 契约对齐)。"""
        return {"pitch_midi": int(self.pitch_midi),
                "onset_sec": round(float(self.onset_sec), 4),
                "offset_sec": round(float(self.offset_sec), 4)}

    def as_dict(self) -> dict:
        return {"node_id": self.node_id, "pitch_midi": self.pitch_midi,
                "onset_sec": round(self.onset_sec, 4),
                "offset_sec": round(self.offset_sec, 4),
                "kept": bool(self.kept), "score": round(self.score, 4),
                "confidence": round(self.confidence, 4),
                "terms": {k: round(v, 4) for k, v in self.terms.items()},
                "evidence": _json_safe(self.evidence),
                "reason": self.reason}


@dataclass
class VagiResult:
    """一次 VAGI 推断的完整输出。Full VAGI inference output."""

    notes: list[dict]              # 保留音符(评测契约事件字典)
    decisions: list[VagiDecision]
    timing_sec: dict
    peak_memory_mb: float
    audio_duration_sec: float
    config_used: dict
    n_nodes: int

    @property
    def kept(self) -> list[VagiDecision]:
        return [d for d in self.decisions if d.kept]

    @property
    def dropped(self) -> list[VagiDecision]:
        return [d for d in self.decisions if not d.kept]

    def rtf(self) -> float:
        """实时因子: VAGI 总耗时 / 音频时长。Real-time factor."""
        total = sum(self.timing_sec.values())
        return total / self.audio_duration_sec if self.audio_duration_sec > 0 else float("inf")

    def as_dict(self) -> dict:
        return {"n_nodes": self.n_nodes,
                "n_kept": len(self.kept), "n_dropped": len(self.dropped),
                "notes": self.notes,
                "decisions": [d.as_dict() for d in self.decisions],
                "timing_sec": {k: round(v, 4) for k, v in self.timing_sec.items()},
                "rtf": round(self.rtf(), 4),
                "peak_memory_mb": round(self.peak_memory_mb, 2),
                "audio_duration_sec": round(self.audio_duration_sec, 3),
                "config_used": self.config_used}


# ---------------------------------------------------------------------------
# 候选合并(跨模型聚类)
# ---------------------------------------------------------------------------

def merge_candidates(candidates: Sequence[CandidateNote],
                     onset_tol: float = _MERGE_ONSET_TOL_SEC) -> list[VagiNode]:
    """跨模型候选聚类: 同音高 + onset 差 ≤ tol + 时间有重叠 → 同一节点。

    贪心聚类(按 onset 排序); 同模型重复候选也并入同节点(票数按去重模型数)。
    节点时间取成员均值(DEV 冻结约定; 评测 ±50ms 容差下均值稳健)。

    Greedy cross-model clustering: same pitch + |Δonset| ≤ tol + temporal
    overlap → one node. Duplicate same-model candidates merge too (votes are
    counted per distinct model). Node times = member means.
    """
    nodes: list[VagiNode] = []
    order = sorted(candidates, key=lambda c: (c.onset_sec, c.pitch_midi))
    for cand in order:
        target = None
        for nd in nodes:
            if nd.pitch_midi != cand.pitch_midi:
                continue
            if abs(nd.onset_sec - cand.onset_sec) > onset_tol:
                continue
            # 时间重叠判定(交集 > 0), 防同音高先后两次出现被误并
            if min(nd.offset_sec, cand.offset_sec) - max(nd.onset_sec, cand.onset_sec) <= 0:
                continue
            target = nd
            break
        if target is None:
            target = VagiNode(node_id=len(nodes), pitch_midi=cand.pitch_midi,
                              onset_sec=cand.onset_sec, offset_sec=cand.offset_sec)
            nodes.append(target)
            target.members = [cand]
        else:
            target.members.append(cand)
            n = len(target.members)
            target.onset_sec = sum(m.onset_sec for m in target.members) / n
            target.offset_sec = sum(m.offset_sec for m in target.members) / n
    return nodes


# ---------------------------------------------------------------------------
# 频谱与模板
# ---------------------------------------------------------------------------

def stft_magnitude(audio: np.ndarray, sr: int, n_fft: int = 4096,
                   hop: int = 512) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """numpy 纯实现幅度 STFT: 返回 (S[bin×帧], freqs[bin], frame_times[帧])。

    帧中心时间 = n·hop/sr(与常见实现一致)。不引入 librosa 依赖(引擎可
    在任何有 numpy 的环境运行; vsai/vsomr 都满足)。末尾不足一帧的尾音
    截断(不补零 — 帧时间语义保持精确, 因果性测试依赖它)。

    Pure-numpy magnitude STFT. Frame center time = n*hop/sr. Tail shorter
    than one window is truncated (no zero-padding) so frame-time semantics
    stay exact — the causality test depends on it.
    """
    x = np.asarray(audio, dtype=np.float64).ravel()
    if x.size < n_fft:
        return (np.empty((n_fft // 2 + 1, 0)), np.fft.rfftfreq(n_fft, 1.0 / sr),
                np.empty(0))
    n_frames = 1 + (x.size - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = x[idx] * np.hanning(n_fft)[None, :]
    S = np.abs(np.fft.rfft(frames, axis=1)).T  # [bin, 帧]
    return S, np.fft.rfftfreq(n_fft, 1.0 / sr), np.arange(n_frames) * hop / sr


def harmonic_template(f0: float, freqs: np.ndarray, cfg: VagiConfig) -> np.ndarray:
    """节点谐波模板向量(bin 轴): a_i(f) = Σ_k k^{-α}·高斯(cents(f, k·f0))。

    Support 限制在 |cents| ≤ 2·tol_cents(其余 bin 为 0 — 稀疏, 降 NNLS 维度)。
    """
    a = np.zeros_like(freqs)
    with np.errstate(divide="ignore"):
        logf = np.log2(np.where(freqs > 0, freqs, 1.0))
    for k in range(1, cfg.max_harmonic + 1):
        fk = k * f0
        if fk >= freqs[-1]:
            break
        cents = 1200.0 * (logf - np.log2(fk))
        amp = float(k) ** (-cfg.template_alpha)
        bump = np.exp(-0.5 * (cents / cfg.tol_cents) ** 2)
        a += amp * bump * (np.abs(cents) <= 2.0 * cfg.tol_cents)
    return a


# ---------------------------------------------------------------------------
# 谐波关系图
# ---------------------------------------------------------------------------

def _overlap_frac(a: VagiNode, b: VagiNode) -> float:
    """时间重叠占比 = 交集 / 较短者时长。Temporal overlap / min duration."""
    inter = min(a.offset_sec, b.offset_sec) - max(a.onset_sec, b.onset_sec)
    denom = min(a.duration, b.duration)
    return max(0.0, inter / denom) if denom > 0 else 0.0


def build_harmonic_graph(nodes: Sequence[VagiNode],
                         cfg: VagiConfig) -> list[dict]:
    """谐波边: k·f_i ≈ f_j(k ∈ [2,K], 音分容差)且时间重叠 ≥ overlap_frac。

    返回边列表 [{parent, child, k, cents_dev, overlap_frac}]。父=低音(可能
    解释子节点的谱), 子=高音(可能是父的谐波伪影 — 竞争项作用对象)。
    """
    edges: list[dict] = []
    for i, a in enumerate(nodes):
        for j, b in enumerate(nodes):
            if i == j:
                continue
            fa, fb = midi_to_hz(a.pitch_midi), midi_to_hz(b.pitch_midi)
            ratio = fb / fa
            k = int(round(ratio))
            if not 2 <= k <= cfg.max_harmonic:
                continue
            dev = abs(cents_between(fb, k * fa))
            if dev > cfg.tol_cents:
                continue
            ov = _overlap_frac(a, b)
            if ov < cfg.overlap_frac:
                continue
            edges.append({"parent": i, "child": j, "k": k,
                          "cents_dev": round(dev, 2),
                          "overlap_frac": round(ov, 4)})
    return edges


# ---------------------------------------------------------------------------
# 非负联合模板拟合
# ---------------------------------------------------------------------------

def _fit_frames(S: np.ndarray, freqs: np.ndarray, nodes: Sequence[VagiNode],
                frame_times: np.ndarray, cfg: VagiConfig
                ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """逐帧 NNLS: 返回 (W[节点×帧], col_norms[节点], residual2[帧])。

    仅在"任意节点活跃"的帧上计算(帧中心 ∈ min onset..max offset);
    W 中非活跃节点的激活仍可非零(其模板落在该帧 support 内) — 活跃门控
    在聚合阶段按各自跨度执行(严格因果)。
    """
    from scipy.optimize import nnls  # 局部导入: scipy 仅此函数需要

    n_nodes = len(nodes)
    if n_nodes == 0 or S.shape[1] == 0:
        return (np.zeros((n_nodes, S.shape[1])), np.ones(n_nodes),
                np.zeros(S.shape[1]))

    # 全体节点模板(全部 bin 上构建, 再取 support 并集切分降维)
    A_full = np.stack([harmonic_template(midi_to_hz(n.pitch_midi), freqs, cfg)
                       for n in nodes], axis=1)  # [bin, 节点]
    support = A_full.sum(axis=1) > 0
    if not support.any():
        # 任何候选都不落在谱 support 上: 声学证据 = 零拟合 + 全残差(诚实)
        s_norm2 = (S ** 2).sum(axis=0)
        return (np.zeros((n_nodes, S.shape[1])), np.ones(n_nodes), s_norm2)
    A = A_full[support]                     # [bin', 节点]
    col_norms = np.linalg.norm(A, axis=0)   # ‖A_:,i‖₂
    S_sub = S[support]                      # [bin', 帧]
    s_out2 = (S[~support] ** 2).sum(axis=0) if (~support).any() else np.zeros(S.shape[1])

    # 活跃帧窗口(并集跨度)
    t_lo = min(n.onset_sec for n in nodes)
    t_hi = max(n.offset_sec for n in nodes)
    active = (frame_times >= t_lo) & (frame_times <= t_hi)

    W = np.zeros((n_nodes, S.shape[1]))
    # 逐帧真实残差平方: support 内 ‖s−Aw‖² + support 外谱能量(所有节点共享)
    residual2 = ((S ** 2).sum(axis=0)).astype(np.float64)
    for t in range(S.shape[1]):
        if not active[t]:
            continue
        s_t = S_sub[:, t]
        w_t, _ = nnls(A, s_t)
        W[:, t] = w_t
        residual2[t] = float(((s_t - A @ w_t) ** 2).sum()) + float(s_out2[t])
    return W, col_norms, residual2


def _node_evidence(nodes: Sequence[VagiNode], W: np.ndarray, col_norms: np.ndarray,
                   S: np.ndarray, frame_times: np.ndarray, residual2: np.ndarray,
                   edges: list[dict], cfg: VagiConfig) -> list[dict]:
    """节点级证据聚合(严格限定各自跨度内帧 — 因果无泄漏)。

    fit_i  = Σ_{T_i} ŵ_i²‖A_i‖² / Σ_{T_i} ‖s_t‖²
    res_i  = mean_{t∈T_i} ‖s_t − Aŵ‖²/‖s_t‖²(用全谱 bin 计算残差)
    pers_i = 激活持续性(帧内 ŵ_i ≥ act_frac·max_j ŵ_j)
    """
    n_nodes, n_frames = W.shape
    s_norm2 = (S ** 2).sum(axis=0)            # ‖s_t‖²(全 bin)
    attributed = (W ** 2) * (col_norms ** 2)[:, None]  # [节点, 帧]
    # 组件能量归属说明: e_i = ŵ_i²‖A_i‖² 是各组件的平方模能量(列间相关时
    # 各组件之和可略偏离 ‖Aw‖² — 残差用 _fit_frames 逐帧真实值, 不相加混淆)。
    ev: list[dict] = []
    # 残差比例(逐帧): ‖s−Aw‖²+support外 / ‖s‖² — _fit_frames 真实计算值
    safe_norm = np.maximum(s_norm2, 1e-12)
    residual_ratio_t = residual2 / safe_norm

    # 谐波支持计数(父/子)
    n_children = [0] * n_nodes
    n_parents = [0] * n_nodes
    parent_ids = [[] for _ in range(n_nodes)]
    child_ids = [[] for _ in range(n_nodes)]
    for e in edges:
        n_children[e["parent"]] += 1
        n_parents[e["child"]] += 1
        parent_ids[e["child"]].append(e["parent"])
        child_ids[e["parent"]].append(e["child"])

    max_w = np.maximum(W.max(axis=0), 1e-12)
    for i, node in enumerate(nodes):
        tmask = (frame_times >= node.onset_sec) & (frame_times <= node.offset_sec)
        n_t = int(tmask.sum())
        tot = float(s_norm2[tmask].sum())
        fit = float(attributed[i, tmask].sum() / tot) if tot > 0 else 0.0
        res = float(residual_ratio_t[tmask].mean()) if n_t and tot > 0 else 1.0
        pers = (float((W[i, tmask] >= _ACT_FRAC * max_w[tmask]).mean())
                if n_t else 0.0)
        ev.append({
            "pitch_midi": node.pitch_midi,
            "onset_sec": node.onset_sec, "offset_sec": node.offset_sec,
            "models": node.models,
            "n_frames_in_span": n_t,
            "fit_energy_share": fit,
            "residual_energy_ratio": res,
            "activation_persistence": pers,
            "harmonic_support_count": n_parents[i],   # 作为父被需要的次数
            "harmonic_child_count": n_children[i],    # 作为子(伪影候选)次数
            "harmonic_parent_nodes": parent_ids[i],
            "harmonic_child_nodes": child_ids[i],
            "model_votes": len(node.models),
            "member_confidences": [round(m.confidence, 4) for m in node.members],
        })
    return ev


# ---------------------------------------------------------------------------
# 联合评分与决策
# ---------------------------------------------------------------------------

def _competition_term(node_idx: int, edges: list[dict],
                      nodes: Sequence[VagiNode], cfg: VagiConfig) -> float:
    """竞争项 comp_j = max_父 overlap·exp(−(Δonset/align_scale)²)。

    起始对齐的谐波子节点获得最大竞争惩罚(伪影谐波通常与父同时起);
    独立演奏的八度音 onset 错开 → 竞争项自动衰减(联合推断, 非固定规则)。
    """
    comp = 0.0
    child_on = nodes[node_idx].onset_sec
    for e in edges:
        if e["child"] != node_idx:
            continue
        d = child_on - nodes[e["parent"]].onset_sec
        comp = max(comp, e["overlap_frac"]
                   * float(np.exp(-(d / cfg.align_scale_sec) ** 2)))
    return comp


def score_nodes(nodes: Sequence[VagiNode], evidence: list[dict],
                edges: list[dict], n_models_active: int,
                cfg: VagiConfig) -> list[VagiDecision]:
    """目标函数与保留判据(公式见模块 docstring 第 6 节)。

    消融: use_harmonic_fit=False → 声学项(fit/residual)置零且不设声学地板
    (图结构-only, 供消融对照 — 预期显著退化); use_continuity=False → 连续性
    项置零。
    """
    decisions: list[VagiDecision] = []
    n_models = max(1, n_models_active)
    for i, node in enumerate(nodes):
        ev = evidence[i]
        fit = ev["fit_energy_share"]
        res = ev["residual_energy_ratio"]
        pers = ev["activation_persistence"]
        vote = ev["model_votes"] / n_models
        if cfg.use_harmonic_fit:
            t_fit = cfg.w_fit * min(1.0, fit / cfg.fit_target)
            t_res = cfg.w_res * (1.0 - min(1.0, res / cfg.residual_target))
        else:
            t_fit = t_res = 0.0
        t_vote = cfg.w_vote * vote
        t_cont = cfg.w_cont * pers if cfg.use_continuity else 0.0
        comp = _competition_term(i, edges, nodes, cfg)
        t_comp = -cfg.w_comp * comp
        if cfg.instrument_range is not None:
            lo, hi = cfg.instrument_range
            rg = 1.0 if lo <= node.pitch_midi <= hi else 0.0
        else:
            rg = 1.0
        t_range = cfg.w_range * rg
        score = t_fit + t_res + t_vote + t_cont + t_comp + t_range

        # 保留判据: 图评分过阈 + 声学地板(全音高一致; 消融 no-fit 时地板关闭)
        floor_ok = (fit >= cfg.min_fit_share) if cfg.use_harmonic_fit else True
        kept = bool(score >= cfg.tau and floor_ok)
        conf = _confidence(fit, vote, pers, cfg)
        if kept:
            reason = (f"kept: score {score:.3f} >= tau {cfg.tau}, fit_share "
                      f"{fit:.4f} >= floor {cfg.min_fit_share}, "
                      f"votes {ev['model_votes']}/{n_models}")
        elif cfg.use_harmonic_fit and fit < cfg.min_fit_share:
            reason = (f"dropped: acoustic floor — fit_share {fit:.4f} < "
                      f"{cfg.min_fit_share} (no independent spectral evidence)")
        else:
            reason = (f"dropped: score {score:.3f} < tau {cfg.tau} "
                      f"(fit={fit:.4f}, votes={ev['model_votes']}, pers={pers:.2f}, "
                      f"comp={comp:.2f})")
        decisions.append(VagiDecision(
            node_id=i, pitch_midi=node.pitch_midi,
            onset_sec=node.onset_sec, offset_sec=node.offset_sec,
            kept=kept, score=score, confidence=conf,
            terms={"fit": t_fit, "residual": t_res, "vote": t_vote,
                   "continuity": t_cont, "competition": t_comp,
                   "range": t_range},
            evidence=ev, reason=reason))
    return decisions


def _confidence(fit: float, vote: float, pers: float, cfg: VagiConfig) -> float:
    """保留音符置信度 ∈ [0,1]: 声学拟合 + 跨模型一致度 + 激活持续性。

    fit 项用无饱和 Michaelis 型映射 fit/(fit+fit_target): 满分需要远超
    fit_target 的能量占比, 避免普通音符轻易饱和到 1.0(冒烟测试实证修正)。
    启发式映射, 非概率; calibration_table 在 DEV 上给出经验可靠性(诚实标注)。
    """
    fit_term = fit / (fit + cfg.fit_target) if fit > 0 else 0.0
    c = 0.5 * fit_term + 0.3 * vote + 0.2 * pers
    return float(min(1.0, max(0.0, c)))


def calibration_table(confidences: Sequence[float], matched: Sequence[bool],
                      n_bins: int = 5) -> list[dict]:
    """置信度分箱可靠性表(DEV 小样本; 不做概率校准声明)。

    ECE = Σ (n_b/N)·|mean_conf_b − match_rate_b|。样本 < n_bins 时如实给
    insufficient_samples 标记。
    """
    conf = np.asarray(confidences, dtype=float)
    ok = np.asarray(matched, dtype=bool)
    if conf.size != ok.size:
        raise ValueError("confidences/matched length mismatch")
    table = []
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    for b in range(n_bins):
        upper_incl = (b == n_bins - 1)
        m = (conf >= edges[b]) & (conf <= edges[b + 1]) if upper_incl \
            else (conf >= edges[b]) & (conf < edges[b + 1])
        close = "]" if upper_incl else ")"
        n = int(m.sum())
        table.append({
            "bin": "[" + f"{edges[b]:.1f},{edges[b + 1]:.1f}" + close,
            "n": n,
            "mean_confidence": round(float(conf[m].mean()), 4) if n else None,
            "match_rate": round(float(ok[m].mean()), 4) if n else None,
        })
    ece = sum(t["n"] / conf.size * abs(t["mean_confidence"] - t["match_rate"])
              for t in table if t["n"]) if conf.size else 0.0
    return table + [{"expected_calibration_error": round(float(ece), 4),
                     "insufficient_samples": bool(conf.size < n_bins)}]


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def infer(audio: np.ndarray, sr: int, candidates: Sequence[CandidateNote],
          cfg: VagiConfig | None = None) -> VagiResult:
    """VAGI 联合推断主入口。

    参数: audio 单声道 float 波形; candidates 各引擎候选(真实推理输出)。
    返回 VagiResult(保留音符 + 全部决策的可解释证据)。
    """
    cfg = cfg or VagiConfig()
    t_start = time.perf_counter()
    x = np.asarray(audio, dtype=np.float64).ravel()
    duration = x.size / float(sr)

    # 0) 候选来源过滤(消融: 去跨模型融合)
    if cfg.candidate_sources is not None:
        candidates = [c for c in candidates if c.model in cfg.candidate_sources]

    # 1) 跨模型聚类
    nodes = merge_candidates(candidates)
    if not nodes:
        return VagiResult(notes=[], decisions=[], timing_sec={"total": 0.0},
                          peak_memory_mb=0.0, audio_duration_sec=duration,
                          config_used=cfg.as_dict(), n_nodes=0)

    # 2) 频谱
    S, freqs, frame_times = stft_magnitude(x, sr, cfg.n_fft, cfg.hop)

    # 3) 谐波图
    edges = build_harmonic_graph(nodes, cfg)

    # 4) 非负联合拟合 + 证据聚合
    W, col_norms, residual2 = _fit_frames(S, freqs, nodes, frame_times, cfg)
    evidence = _node_evidence(nodes, W, col_norms, S, frame_times,
                              residual2, edges, cfg)

    # 5) 联合评分与决策
    n_models_active = len({c.model for c in candidates})
    decisions = score_nodes(nodes, evidence, edges, n_models_active, cfg)

    timing = {"total": time.perf_counter() - t_start}
    peak_mb = _peak_memory_mb()
    return VagiResult(
        notes=[d.as_note() for d in decisions if d.kept],
        decisions=decisions, timing_sec=timing, peak_memory_mb=peak_mb,
        audio_duration_sec=duration, config_used=cfg.as_dict(),
        n_nodes=len(nodes))


def _peak_memory_mb() -> float:
    """进程峰值 RSS(资源开销诚实计量; resource 是 POSIX 标准接口)。"""
    try:
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    except Exception:
        return 0.0  # 平台无 resource 时如实返回 0(不伪造)


def _json_safe(obj):
    """递归 JSON 安全化(numpy 标量/数组 → 原生类型; 不静默丢信息)。"""
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return obj
