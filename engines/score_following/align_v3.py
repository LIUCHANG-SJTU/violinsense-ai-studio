"""VS-Align V3 — Uncertainty-Guided Causal Score Following (VSAlignFollower).

======================================================================
数学模型 (Mathematical model)
======================================================================
因果隐状态 s_t = (i_t, v_t, σ²_v, f_t, t_ref):
  i_t   下一期望匹配的乐谱 target 索引
  v_t   累计速度比(演奏 BPM / 名义 BPM), σ²_v 其对数域方差
  f_t   已匹配位置的前沿 max(matched index) — 结构先验的"旧地/新地"判据
  t_ref 最后可靠匹配的观测时刻

因子化观测模型(逐事件贝叶斯滤波式打分, 全部代价取负对数似然口径):
  p(y_t | s) ∝ exp(-( C_pitch + C_time + C_jump + C_struct + C_disturb ))
  - C_pitch: 音高一致 → 0; 否则该转移不存在(match 分支要求严格相等)
  - C_time = λ_t · ρ,  ρ = min(ρ_cap, |Δt_obs − Δbeats·beat_len/v| / σ_t),
    σ_t = σ0 · (1 + κ·√σ²_v) — 节奏证据与速度不确定性联合标定:
    速度方差大的假设其时序残差容忍度更宽(联合观测, 消融项 3)
  - C_jump = λ_j·|Δtarget| + C_struct(结构先验)
  - C_struct(结构先验, 由乐谱结构索引 StructureIndex 驱动):
      * 对应位置跳跃 j == partner[f+1]     → −w_strong  (重复段平行位移)
      * 乐句边界着陆 j ∈ phrase_starts     → −w_weak
      * 无结构理由重访旧地 j ≤ f_t          → +w_restart (回跳/回奏须有
        结构依据; 纯滞后的"回退匹配"被显式惩罚 — 这是重复乐句消歧的主项)
  - 扰动分支(每种扰动显式状态或代价, 不静默吞掉):
      错音   WRONG: 位置不动, C_wrong(失配清零确认进度)
      漏音   SKIP:  持续静默(间隙 > τ_skip)时显式前跳候选, C_skip·Δ
      停顿   HOLD:  静默且未超 τ_skip → 位置不动(0 代价, 伴奏冻结)
      回跳   BACK:  lookback 窗内回退匹配 + 结构先验(有据回跳打折)
      跨段   RELO:  不确定性驱动的全局倒排索引候选 + 证据债确认
  转移后验: s_t 后验 ∝ Σ_{s_{t-1}} p(y_t|s_t) p(s_t|s_{t-1}) p(s_{t-1}|y_{1:t-1}),
  由有限宽度束搜索近似(束机制/提交门控继承已验收的 align_v2/align_v22)。

不确定性引导 (uncertainty guidance, 全部因果 — 只用已见前缀):
  u_t = (w_e·H_n + w_p·spread_n + w_c·cw_n) / Σw
  - H_n      束归一化假设熵(代价 softmax, 温度 T_e)
  - spread_n 束内位置跨度归一化
  - cw_n     束最优假设连续失配计数归一化
  状态切换(自适应, 替代 V2.2 固定 relo_trigger_wrong):
      u < u_wide           → LOCAL  (仅常规窗口)
      u_wide ≤ u < u_global → WIDE   (前向扩窗 resync_lookahead)
      u ≥ u_global          → GLOBAL (音高倒排索引全谱候选 + 证据债)
  扩束: beam_width_t = base + round(expand·u_t) (上界 max_beam_width)
  提交门控叠加: calibrated confidence < hold_min 时否决本步任何
  committed 位置变更(回滚并转 pending) — 不确定性高时伴奏安全冻结。

置信度 (calibrated confidence, 诚实边界见下):
  risk = clip(w1·H_n + w2·spread_n + w3·(1 − min(1, gap/2)))
  pending 时 risk = max(risk, r_pending); 失配时 risk = max(risk, r·cw)
  conf = 1 − risk;  hold = state ∈ {paused, safety_pause, relocalizing}
         或 pending 或 conf < hold_min (与 AdaptiveScheduler 的
         _HOLD_AUTO + pending 语义对齐, 输出 hold/hold_reason 字段)。
  校准检查: calibration_ece() 在基准协议中对 (conf, |误差|≤0.5) 样本
  做 分箱可靠性 + 期望校准误差(ECE) 报告 — 该检查是"检验"而非
  "已校准"的声明。

与 V2.2 的关系: 束搜索/提交门控/确认周期/速度卫生(隐含比带 EMA、
回跳与结构跳跃不入 EMA)全部继承自已验收的 align_v2/align_v22;
本文件不修改它们 — 扩展点为 _expand(因子化代价)/
_relocalization_candidates(状态切换)/step(不确定性包装 + 否决)。

诚实边界 (honest boundaries):
  1. 单声部 MIDI note-on 事件跟随, 不含音频特征; 观测粒度 = 事件级。
  2. confidence/conf_calibrated 是束内相对度量经固定映射归一化,
     **未经概率校准** — ECE 检查结果如实随基准报告, 不宣称真实概率。
  3. 完全重复乐句(同音高序列多解)存在信息论意义的不可辨识性:
     音高序列相同则任何因果算法都无法从音高单独消歧; V3 的结构先验
     只在"回访旧地 vs 推进新地"可分离的场景提供判据, 其余场景表达
     歧义(高熵)并冻结提交 — 以安全性而非精度宣称。
  4. 结构索引只检测音高精确重复段(maximal runs); 无重复素材的段落
     没有结构签名, 跨段跳转仅靠不确定性触发加速, 不靠结构先验。
  5. dedup 键继承 V2(不含 tempo_var/max_matched_idx) — 同位置不同
     方差路径可能合并, 保留代价更低者; 对结果影响见基准报告。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from engines.score_following.align_v2 import BeamStep, Hypothesis
from engines.score_following.align_v22 import (
    AdaptiveRelocFollower,
    AdaptiveRelocParams,
)
from engines.score_following.online_align import ScoreTarget


# ---------------------------------------------------------------------------
# 结构索引: 乐谱重复段检测(因果合法 — 只用乐谱本身, 与观测无关)
# ---------------------------------------------------------------------------

@dataclass
class StructureIndex:
    """乐谱结构索引: 重复段对应关系 + 乐句边界(供结构先验查询)。

    EN: Score-structure index built from exact pitch-repeat runs. Pure
    score-side knowledge — using it never violates causality.
    """
    partner: dict[int, int] = field(default_factory=dict)
    # 对应位置映射(双向): 重复段内 k ↔ 平行段对应位置
    phrase_starts: set[int] = field(default_factory=set)
    runs: list[tuple[int, int, int]] = field(default_factory=list)  # (p, q, L)


def build_structure_index(
    targets: list[ScoreTarget], min_run: int = 3, max_occ_per_gram: int = 12
) -> StructureIndex:
    """检测极大精确音高重复段(3-gram 锚定 + 前向极大延拓)。

    EN: Detect maximal exact pitch-repeat runs. Anchors are 3-grams;
    each anchor pair is extended forward to a maximal run. Occurrences
    per gram are capped (deterministic: ascending index) to bound the
    O(k²) pair enumeration. For each landing position q we keep only the
    earliest-starting run (maximal backward), then claim partner entries
    longest-run-first so short spurious runs never overwrite real ones.

    复杂度: O(n·k̄ + P·L), k̄ = 每 gram 出现数(有帽), P = 锚点对数。
    """
    T = [t.midi for t in targets]
    n = len(T)
    grams: dict[tuple[int, int, int], list[int]] = {}
    for i in range(n - min_run + 1):
        key = (T[i], T[i + 1], T[i + 2])
        occ = grams.setdefault(key, [])
        if len(occ) < max_occ_per_gram:      # 有帽: 确定性(升序保留前 K)
            occ.append(i)
    runs: dict[tuple[int, int], int] = {}    # (p, q) → L, 保留最长
    for occ in grams.values():
        if len(occ) < 2:
            continue
        for a in range(len(occ)):
            for b in range(a + 1, len(occ)):
                p0, q0 = occ[a], occ[b]
                L = min_run
                # 前向极大延拓(q0 > p0 ⇒ q0+L < n 蕴含 p0+L < n)
                while q0 + L < n and T[p0 + L] == T[q0 + L]:
                    L += 1
                key = (p0, q0)
                if L > runs.get(key, 0):
                    runs[key] = L
    # 极大化: 丢弃被其他 run 沿对角线包含的后缀式 run((p,q) 同步后移的
    # 短版本), 否则 phrase_starts/partner 会被碎片污染(实证: A-A 段的
    # (1,17,7)…(7,23,1) 全是 (0,16,8) 的后缀)。
    # Maximalization: drop suffix runs subsumed along the diagonal by a
    # longer run with the same shift — otherwise phrase_starts/partner
    # get polluted by fragments of the true maximal run.
    maximal: list[tuple[int, int, int]] = []
    for (p0, q0), L0 in sorted(runs.items(), key=lambda kv: (-kv[1], kv[0])):
        subsumed = any(
            (p1, q1) != (p0, q0)
            and p1 <= p0 and q1 <= q0 and (p0 - p1) == (q0 - q1)
            and L0 <= L1 - (p0 - p1)
            for (p1, q1), L1 in runs.items())
        if not subsumed:
            maximal.append((p0, q0, L0))
    maximal.sort(key=lambda r: (-r[2], r[0], r[1]))
    idx = StructureIndex()
    for p, q, L in maximal:
        if L < min_run:
            continue
        idx.runs.append((p, q, L))
        idx.phrase_starts.add(p)
        idx.phrase_starts.add(q)
        for k in range(L):
            a, b = p + k, q + k
            if a not in idx.partner:         # first-wins(最长段优先)
                idx.partner[a] = b
            if b not in idx.partner:
                idx.partner[b] = a
    idx.phrase_starts.add(0)                 # 谱首永远是合法回跳边界
    return idx


def calibration_ece(pairs: list[tuple[float, bool]], n_bins: int = 5,
                    ) -> dict:
    """简单置信度校准检查: 分箱可靠性 + ECE(期望校准误差)。

    EN: Reliability-bin ECE over (confidence, correct) samples. This is a
    *check*, not a calibration procedure — it reports miscalibration
    honestly instead of fixing it.

    pairs: (confidence ∈ [0,1], correct)。返回逐箱
    (mean_conf, acc, n) 与总体 ECE。样本为空 → ece=None(不伪造)。
    """
    if not pairs:
        return {"ece": None, "bins": [], "n": 0,
                "note": "no samples — ECE undefined, not fabricated"}
    bins: list[list[float]] = [[] for _ in range(n_bins)]  # 每箱 [conf, hit]
    for c, hit in pairs:
        b = min(n_bins - 1, max(0, int(c * n_bins)))
        bins[b].append([c, 1.0 if hit else 0.0])
    out_bins = []
    ece = 0.0
    total = len(pairs)
    for b, items in enumerate(bins):
        if not items:
            out_bins.append({"bin": b, "n": 0, "mean_conf": None, "acc": None})
            continue
        mc = sum(x[0] for x in items) / len(items)
        acc = sum(x[1] for x in items) / len(items)
        out_bins.append({"bin": b, "n": len(items),
                         "mean_conf": round(mc, 4), "acc": round(acc, 4)})
        ece += (len(items) / total) * abs(mc - acc)
    return {"ece": round(ece, 4), "bins": out_bins, "n": total}


# ---------------------------------------------------------------------------
# 参数 / 假设 / 输出契约
# ---------------------------------------------------------------------------

@dataclass
class VSAlignParams(AdaptiveRelocParams):
    """V3 参数: 继承 V2.2 全部参数 + 不确定性引导五组新参数。"""

    # -- 不确定性度量与状态切换(自适应重定位) --
    entropy_temp: float = 1.5         # 代价 softmax 温度(假设熵)
    w_entropy: float = 0.4            # u_t 中熵权重
    w_spread: float = 0.2             # u_t 中束位置跨度权重
    w_wrong: float = 1.0              # u_t 中连续失配权重
    spread_norm_scale: float = 8.0    # 位置跨度归一化尺度(targets 数)
    cw_norm_scale: float = 4.0        # 失配计数归一化尺度
    u_wide: float = 0.15              # LOCAL→WIDE 阈值
    u_global: float = 0.30            # →GLOBAL 阈值(=V2.2 cw≥2 等效点)
    adaptive_switch: bool = True      # False = 消融: 固定 cw 阈值切换
    # -- 扩束 --
    beam_width_base: int = 8
    beam_expand: float = 4.0          # width = base + round(expand·u)
    max_beam_width: int = 16
    # -- 因子化时序观测(联合节奏观测, 消融项 3) --
    t_res_weight: float = 1.0         # λ_t(=0 → 去联合节奏观测)
    t_res_sigma0: float = 0.12        # 基础时序残差尺度(秒)
    tempo_var_alpha: float = 0.30     # 对数域方差 EMA
    tempo_var_gain: float = 3.0       # σ_t = σ0·(1+gain·√var)
    t_res_cap: float = 3.0            # ρ 上限(截断, 抗离群)
    # -- 结构先验(消融项 1) --
    struct_weight: float = 1.2        # 对应位置/边界折扣强度
    struct_restart_cost: float = 0.6  # 无结构理由重访旧地代价
    # -- 静默跳转(漏音显式分支) --
    skip_after_factor: float = 3.0    # 静默 > factor×名义拍长 → 允许跳转
    skip_max_targets: int = 4         # 单步跳转候选数上界
    skip_cost_per_target: float = 0.45
    # -- 置信度驱动的安全伴奏 --
    hold_min: float = 0.40            # conf < 该值 → hold + 提交否决
    risk_w_entropy: float = 0.40
    risk_w_spread: float = 0.20
    risk_w_gap: float = 0.40
    risk_pending_floor: float = 0.55
    risk_wrong_floor: float = 0.15    # 每次连续失配抬升 risk 的下限步进
    confidence_veto: bool = True      # False = 消融: 关闭低置信提交否决


@dataclass
class V3Hypothesis(Hypothesis):
    """V3 假设: 继承 V2 全部字段 + 速度方差 + 匹配前沿。"""
    tempo_var: float = 0.0        # 对数速度比的方差(联合时序观测用)
    max_matched_idx: int = -1     # 匹配前沿(结构先验"旧地/新地"判据)


@dataclass
class AlignV3Step(BeamStep):
    """V3 输出契约: 继承 BeamStep 全部字段(P0-D/提交门控语义不变) +
    V3 不确定性诊断与安全伴奏字段。"""
    conf_calibrated: float = 0.0    # 归一化置信度(未概率校准 — 见诚实边界)
    hold: bool = False              # True → 伴奏应进入 HOLD(等待策略接口)
    hold_reason: str = ""           # hold 触发原因(state/pending/low_confidence)
    regime: str = "local"           # 本步重定位状态切换: local/wide/global
    uncertainty_u: float = 0.0      # 归一化不确定性 u_t ∈ [0,1]
    hypothesis_entropy: float = 0.0  # 归一化假设熵 H_n(诊断)
    pos_spread_norm: float = 0.0    # 归一化束位置跨度(诊断)
    commit_vetoed: bool = False     # 本步低置信提交否决是否触发
    beam_width_used: int = 0        # 本步实际束宽(扩束诊断)


class VSAlignFollower(AdaptiveRelocFollower):
    """V3: 不确定性引导的因果乐谱跟随器。

    EN: Inherits the accepted V2.2 beam machinery (commit gate,
    confirmation cycles, tempo hygiene, pitch inverted index) untouched.
    V3 adds: factorized observation costs with tempo-variance-aware
    timing, an uncertainty-driven local/wide/global relocation regime,
    uncertainty-driven beam expansion, a score-structure prior, an
    explicit skip branch for silent gaps, and confidence-based commit
    veto / HOLD signalling. All expansion logic lives in THIS file;
    align_v2/align_v22 are imported, never modified.
    """

    def __init__(
        self,
        targets: list[ScoreTarget],
        nominal_bpm: float = 96.0,
        params: AdaptiveRelocParams | None = None,
    ) -> None:
        if params is None:
            p: AdaptiveRelocParams = VSAlignParams()
        elif isinstance(params, VSAlignParams):
            p = params
        else:
            from dataclasses import asdict

            p = VSAlignParams(**asdict(params))
        super().__init__(targets, nominal_bpm, p)
        # 束宽动态化: 基础值取自 V3 参数(覆盖 V2 固定 beam_width)
        self.p.beam_width = self.p.beam_width_base
        # 初始假设升级为 V3Hypothesis(基础 __init__ 只造 V2 Hypothesis)
        self.beam = [V3Hypothesis(
            score_index=0, last_matched_idx=-1, tempo_ratio=1.0,
            last_match_time=None, cum_cost=0.0, consecutive_wrong=0,
            matched_beats=self.targets[0].onset_beats,
            max_matched_idx=-1,
        )]
        # 乐谱结构索引(只依赖乐谱 — 不引入未来观测信息)
        self.structure = build_structure_index(targets)
        self._regime: str = "local"
        self._u: float = 0.0
        self._entropy: float = 0.0
        self._spread_n: float = 0.0
        # 诊断: 状态切换史 / 扰动分支显式计数
        self.regime_log: list[dict] = []
        self.disturbance_stats: dict[str, int] = {
            "wrong": 0, "skip": 0, "hold": 0, "back": 0, "relo": 0,
        }
        self.veto_count: int = 0

    # -- 不确定性度量(只用当前束 = 已见前缀的后验, 因果) -------------------

    def _posterior_uncertainty(self) -> None:
        """计算 u_t / H_n / spread_n 并决定本步状态切换 LOCAL/WIDE/GLOBAL。

        EN: All inputs are the pre-update beam (posterior of the seen
        prefix) — strictly causal. Entropy/spread are computed over the
        ALIGNED subset only (consecutive_wrong == 0 with a real match):
        the always-present wrong-note successor would otherwise dilute
        the entropy signal and fire spurious WIDE regimes in clean
        tracking (smoke-job evidence). A fully lost beam falls back to
        the mismatch term.
        """
        p = self.p
        beam = self.beam
        best = beam[0]
        aligned = [h for h in beam
                   if h.consecutive_wrong == 0 and h.last_matched_idx >= 0]
        h_n = spread_n = 0.0
        if len(aligned) >= 2:
            # 按位置簇(last_matched_idx)聚合后计算熵 — 同位置不同速度/
            # 时间路径的近重复假设不构成真歧义, 不应抬升不确定性
            # (冒烟实证: 它们曾把干净跟踪误推入 WIDE 并否决末音提交)。
            # EN: cluster aligned hypotheses by anchor position before
            # computing entropy — near-duplicates at the same position are
            # not genuine ambiguity (smoke evidence: they pushed clean
            # tracking into spurious WIDE and vetoed the final commit).
            costs = [h.cum_cost for h in aligned]
            m = min(costs)
            temp = max(p.entropy_temp, 1e-6)
            clusters: dict[int, float] = {}
            for h, c in zip(aligned, costs):
                clusters[h.last_matched_idx] = (
                    clusters.get(h.last_matched_idx, 0.0)
                    + math.exp(-(c - m) / temp))
            positions = sorted(clusters)
            if len(positions) >= 2:
                z = sum(clusters.values())
                w = [clusters[pos] / z for pos in positions]
                hh = -sum(pw * math.log(pw) for pw in w if pw > 1e-12)
                h_n = hh / math.log(len(positions))
                spread = positions[-1] - positions[0]
                spread_n = min(1.0, spread / max(p.spread_norm_scale, 1.0))
            # 单位置簇(多路径同锚点): 无位置歧义, h_n/spread 保持 0
        cw_n = min(1.0, best.consecutive_wrong / max(p.cw_norm_scale, 1.0))
        u = (p.w_entropy * h_n + p.w_spread * spread_n
             + p.w_wrong * cw_n) / (p.w_entropy + p.w_spread + p.w_wrong)
        self._entropy, self._spread_n, self._u = h_n, spread_n, u
        if not p.adaptive_switch:
            # 消融: 固定 cw 阈值切换(等效 V2.2 的 relo_trigger_wrong=2)
            self._regime = "local" if best.consecutive_wrong < 2 else "global"
        elif u >= p.u_global:
            self._regime = "global"
        elif u >= p.u_wide:
            self._regime = "wide"
        else:
            self._regime = "local"

    def _adaptive_beam_width(self) -> int:
        """扩束: width = base + round(expand·u), 上界 max_beam_width。"""
        p = self.p
        if not p.adaptive_switch:
            return p.beam_width_base
        return min(p.max_beam_width,
                   p.beam_width_base + int(round(p.beam_expand * self._u)))

    # -- 结构先验 -----------------------------------------------------------

    def _structural_adjust(self, hyp: V3Hypothesis, j: int) -> float:
        """结构先验代价调整(负 = 折扣, 正 = 惩罚)。

        EN: Negative = structural discount, positive = restart penalty.
        - correspondence jump (j == partner[f+1]) → −struct_weight
        - phrase-boundary landing (j ∈ phrase_starts) → −0.5·struct_weight
        - unjustified revisit of already-matched territory (j ≤ frontier,
          neither of the above) → +struct_restart_cost
        """
        p = self.p
        if p.struct_weight <= 0.0:
            return 0.0
        frontier = max(hyp.max_matched_idx, hyp.last_matched_idx)
        f_next = hyp.last_matched_idx + 1
        if (hyp.last_matched_idx >= 0
                and self.structure.partner.get(f_next) == j):
            return -p.struct_weight                      # 平行段对应位移
        if j in self.structure.phrase_starts:
            return -0.5 * p.struct_weight                # 乐句边界着陆
        if frontier >= 0 and j <= frontier:
            return p.struct_restart_cost                 # 无据重访旧地
        return 0.0

    # -- 因子化展开(完整重实现; 不改基类) ----------------------------------

    def _expand(self, hyp: Hypothesis, obs_time: float,
                obs_midi: int | None) -> list[tuple[Hypothesis, float]]:
        """单观测下的因子化后继展开(扰动分支显式枚举)。

        EN: Factorized successor enumeration. Match transitions require
        exact pitch equality (C_pitch=0 else branch absent); timing cost
        uses the joint tempo-variance-aware scale; structural prior and
        disturbance branches (wrong/skip/hold/back/finished/relo) are
        explicit and counted in disturbance_stats — nothing is silently
        swallowed.
        """
        p = self.p
        n = len(self.targets)
        out: list[tuple[Hypothesis, float]] = []
        vh = hyp if isinstance(hyp, V3Hypothesis) else V3Hypothesis(**{
            f: getattr(hyp, f) for f in hyp.__dataclass_fields__})

        dt_obs = None
        if vh.last_match_time is not None:
            dt_obs = obs_time - vh.last_match_time
        sigma_t = p.t_res_sigma0 * (1.0 + p.tempo_var_gain
                                    * math.sqrt(max(vh.tempo_var, 0.0)))

        def _time_cost(expected_dt: float) -> float:
            """联合节奏观测代价(λ_t 加权, 截断式); λ_t=0 时恒 0(消融)。"""
            if dt_obs is None or p.t_res_weight <= 0.0:
                return 0.0
            rho = min(p.t_res_cap,
                      abs(dt_obs - expected_dt) / max(sigma_t, 1e-3))
            return p.t_res_weight * rho

        # (1) 错音 WRONG: 观测不可解释 → 位置不动 + 显式代价; 时序按
        #     "单拍期望间隔"计残差; 失配清零确认进度(P0.1 语义继承)。
        beat_len = 60.0 / self.nominal_bpm
        wrong = vh.clone()
        wrong.cum_cost += (p.wrong_note_cost
                           + 0.3 * _time_cost(beat_len / max(vh.tempo_ratio, 0.3)))
        wrong.consecutive_wrong += 1
        wrong.confirm_streak = 0
        out.append((wrong, p.wrong_note_cost))
        self.disturbance_stats["wrong"] += 1

        # (2) 匹配 MATCH: 双向窗口(前向正常/漏音, 回退=回跳); WIDE/GLOBAL
        #     状态或持续失配 → 前向扩窗(不确定性驱动的扩窗, 替代固定 cw 阈值)。
        hi_window = (p.resync_lookahead
                     if (self._regime in ("wide", "global")
                         or vh.consecutive_wrong >= p.resync_after_wrong)
                     else p.lookahead)
        hi = min(n, vh.score_index + hi_window + 1)
        lo = max(0, vh.score_index - p.lookback)
        for idx in list(range(lo, vh.score_index)) + list(range(vh.score_index, hi)):
            t = self.targets[idx]
            if t.midi != obs_midi:
                continue
            succ = vh.clone()
            jump = idx - vh.score_index
            # C_jump + C_struct(结构先验; 跳转才计, 常规 +1 前进不调结构项)
            succ.cum_cost += p.jump_cost_per_target * abs(jump)
            if jump != 0:
                succ.cum_cost += self._structural_adjust(vh, idx)
                if jump < 0:
                    self.disturbance_stats["back"] += 1
            # C_time(联合节奏观测): 期望间隔按目标拍差与假设速度计算
            if dt_obs is not None:
                prev_beats = (self.targets[vh.last_matched_idx].onset_beats
                              if vh.last_matched_idx >= 0 else 0.0)
                d_beats = t.onset_beats - prev_beats
                expected_dt = (abs(d_beats) * beat_len
                               / max(vh.tempo_ratio, 0.3))
                succ.cum_cost += 0.3 * _time_cost(expected_dt)
            succ.score_index = idx + 1
            succ.last_matched_idx = idx
            succ.matched_beats = t.onset_beats
            succ.consecutive_wrong = 0
            succ.max_matched_idx = max(vh.max_matched_idx, idx)
            # 确认周期(P0.2 继承): 相邻匹配延续周期; 结构位移开启新周期
            if vh.last_matched_idx >= 0 and abs(idx - vh.last_matched_idx) <= 1:
                succ.confirm_streak = vh.confirm_streak + 1
            else:
                succ.confirm_streak = 1
            # 速度 EMA(隐含比带门, 继承 V2.2) + 对数域方差更新(V3 联合观测)
            if vh.last_match_time is not None and 0 <= jump <= p.lookahead:
                d_dt = obs_time - vh.last_match_time
                prev_beats = (self.targets[vh.last_matched_idx].onset_beats
                              if vh.last_matched_idx >= 0 else 0.0)
                d_beats = t.onset_beats - prev_beats
                if (d_beats > 0 and d_dt >= 0.02
                        and d_dt <= p.max_tempo_dt_sec):
                    implied = (d_beats * beat_len) / d_dt
                    band_lo = p.min_tempo_ratio * p.tempo_band_margin
                    band_hi = p.max_tempo_ratio * p.tempo_band_margin
                    if band_lo <= implied <= band_hi:
                        clamped = min(band_hi, max(band_lo, implied))
                        new_ratio = round(
                            (1 - p.tempo_ema_alpha) * vh.tempo_ratio
                            + p.tempo_ema_alpha * clamped, 4)
                        # 方差: 对数域新息的 EMA(速度不确定性大 → σ_t 宽)
                        innov2 = (math.log(clamped / max(vh.tempo_ratio, 0.1))) ** 2
                        succ.tempo_var = round(
                            (1 - p.tempo_var_alpha) * vh.tempo_var
                            + p.tempo_var_alpha * min(innov2, 1.0), 5)
                        succ.tempo_ratio = new_ratio
            succ.last_match_time = obs_time
            # 重定位证据债抵扣(继承 V2.2)
            if succ.relo_debt > 0:
                refund = min(1.0, succ.relo_debt)
                succ.relo_debt -= refund
                succ.cum_cost -= refund
            out.append((succ, 0.0))

        # (3) 漏音 SKIP(显式分支): 持续静默超过 τ_skip → 有界前跳候选。
        #     仅从"在跟"假设(cw=0)生成 — 陈旧滞后路径(早已停止匹配)的
        #     假性长静默会污染跳转候选(冒烟作业实证)。
        #     EN: spawn skips only from live hypotheses (cw == 0); stale
        #     paths that stopped matching long ago would fabricate a long
        #     silence and pollute the skip candidates (smoke-job evidence).
        #     未超阈值或 obs 非静默 → 只走 HOLD(停顿语义, 不静默吞掉)。
        if obs_midi is None:
            silence = (dt_obs if dt_obs is not None
                       else 0.0 if vh.last_match_time is None
                       else obs_time - vh.last_match_time)
            skip_threshold = p.skip_after_factor * beat_len / max(vh.tempo_ratio, 0.3)
            if (silence > skip_threshold and vh.consecutive_wrong == 0
                    and vh.score_index < n):
                for k in range(1, min(p.skip_max_targets, n - vh.score_index) + 1):
                    sk = vh.clone()
                    sk.score_index = vh.score_index + k
                    sk.consecutive_wrong = 0
                    sk.cum_cost += p.skip_cost_per_target * k   # 显式跳转代价
                    out.append((sk, 0.0))
                    self.disturbance_stats["skip"] += 1
                hold = vh.clone()
                hold.cum_cost += 0.0                            # 停顿: 不动免费
                out.append((hold, 0.0))
                self.disturbance_stats["hold"] += 1
            else:
                hold = vh.clone()
                out.append((hold, 0.0))
                self.disturbance_stats["hold"] += 1

        # (4) 演奏结束(继承缺陷 2 修复): 末尾多余观测按错音计
        if vh.score_index >= n and obs_midi is not None:
            fin = vh.clone()
            fin.cum_cost += p.wrong_note_cost
            out.append((fin, p.wrong_note_cost))

        # (5) 重定位候选钩子: V3 在 hook 内部做状态切换分发(见下)
        out.extend(self._relocalization_candidates(vh, obs_time, obs_midi))
        return out

    def _relocalization_candidates(
        self, hyp: Hypothesis, obs_time: float, obs_midi: int | None
    ) -> list[tuple[Hypothesis, float]]:
        """V3 重定位: 状态切换驱动的全局候选(替代固定 relo_trigger_wrong)。

        EN: LOCAL/WIDE regimes spawn nothing (wide = window expansion in
        _expand); GLOBAL regime spawns bounded inverted-index candidates
        with evidence debt + structural adjustment. Regime itself is set
        causally from the pre-update beam.
        """
        if obs_midi is None or self._regime != "global":
            return []
        vh = hyp if isinstance(hyp, V3Hypothesis) else None
        if vh is None:
            return []
        occ = self.pitch_index.get(obs_midi)
        if not occ:
            return []
        lo = vh.score_index - self.p.lookback
        hi = vh.score_index + self.p.lookahead
        cands = [i for i in occ if not lo <= i < hi]
        if not cands:
            return []
        cands.sort(key=lambda i: abs(i - vh.score_index))
        cands = cands[: self.p.relo_max_candidates]
        out: list[tuple[Hypothesis, float]] = []
        for idx in cands:
            h = vh.clone()
            t = self.targets[idx]
            h.score_index = idx + 1
            h.last_matched_idx = idx
            h.matched_beats = t.onset_beats
            h.consecutive_wrong = 0
            h.confirm_streak = 0
            h.last_match_time = obs_time        # 重着陆锚点; 本转移不入 EMA
            h.relo_debt = float(self.p.relo_confirm_notes)
            h.max_matched_idx = max(vh.max_matched_idx, idx)
            cost = (self.p.relo_penalty
                    + self.p.relo_distance_cost * abs(idx - vh.score_index)
                    + self._structural_adjust(vh, idx))     # 结构先验
            h.cum_cost += cost
            out.append((h, self.p.relo_penalty))
        self.relo_spawns += len(out)
        self.disturbance_stats["relo"] += len(out)
        self.relo_log.append({
            "step": self.step_count, "regime": self._regime,
            "u": round(self._u, 3),
            "parent_lmi": vh.last_matched_idx,
            "parent_cw": vh.consecutive_wrong,
            "spawns": list(cands),
        })
        return out

    # -- 因果接口 ------------------------------------------------------------

    def step(self, obs_time_sec: float, obs_midi: int | None) -> AlignV3Step:
        """消费一个因果观测。只依赖当前与历史输入(与 V2 同契约)。

        EN: (1) compute uncertainty from the pre-update beam and fix this
        step's regime + adaptive beam width; (2) delegate the accepted
        V2.2 inference/commit-gate machinery via super().step; (3) build
        the calibrated-confidence HOLD signal, veto any committed change
        made while confidence < hold_min (rollback + pending), and wrap
        everything into an AlignV3Step.
        """
        # 不确定性 → 状态切换 + 扩束(全部来自已见前缀的后验, 因果)
        self._posterior_uncertainty()
        self.p.beam_width = self._adaptive_beam_width()
        pre_committed = (self.committed_idx, self.committed_time,
                         self.committed_beats, self.committed_ratio,
                         self.committed_epoch)
        out = super().step(obs_time_sec, obs_midi)

        # calibrated confidence(归一化, 未概率校准 — 见模块诚实边界)
        p = self.p
        gap_n = 1.0 - min(1.0, out.beam_gap / 2.0)
        risk = p.risk_w_entropy * self._entropy \
            + p.risk_w_spread * self._spread_n \
            + p.risk_w_gap * gap_n
        if out.relocalization_pending:
            risk = max(risk, p.risk_pending_floor)
        risk = max(risk, min(0.9, p.risk_wrong_floor
                             * self.beam[0].consecutive_wrong))
        risk = min(1.0, max(0.0, risk))
        conf = round(1.0 - risk, 3)

        # 低置信提交否决: 本步 committed 位置发生任何变更且 conf < hold_min
        # → 回滚到步前锚点并转 pending。小步(+1)提交同样拦截 — 否则歧义期
        # 跟随错误路径的逐格滑移会绕过安全门(冒烟作业实证)。
        # EN: veto ANY committed change made while conf < hold_min — local
        # +1 drift along a wrong-but-tied path must not bypass the gate.
        vetoed = False
        changed = (self.committed_idx != pre_committed[0]
                   or self.committed_epoch > pre_committed[4])
        if p.confidence_veto and changed and conf < p.hold_min:
            (self.committed_idx, self.committed_time, self.committed_beats,
             self.committed_ratio, self.committed_epoch) = pre_committed
            self.relo_pending = True
            vetoed = True
            self.veto_count += 1

        # HOLD 信号(与 AdaptiveScheduler _HOLD_AUTO + pending 对齐)
        if out.state in ("paused", "safety_pause", "relocalizing"):
            hold, reason = True, f"state:{out.state}"
        elif vetoed or out.relocalization_pending:
            hold, reason = True, "pending"
        elif conf < p.hold_min:
            hold, reason = True, "low_confidence"
        else:
            hold, reason = False, ""

        step = AlignV3Step(
            obs_time_sec=out.obs_time_sec,
            obs_midi=out.obs_midi,
            score_index=out.score_index,
            score_beats=out.score_beats,
            estimated_beats=(round(self.committed_beats, 3) if vetoed
                             else out.estimated_beats),   # 否决 → 冻结锚点
            tempo_ratio=out.tempo_ratio,
            state=out.state,
            confidence=conf if vetoed else out.confidence,
            uncertainty=round(1.0 - (conf if vetoed else out.confidence), 3),
            beam_width=out.beam_width,
            beam_gap=out.beam_gap,
            pos_spread=out.pos_spread,
            committed_index=self.committed_idx,
            committed_beats=round(self.committed_beats, 3),
            relocalization_pending=self.relo_pending,
            confirmation_count=out.confirmation_count,
            committed_epoch=self.committed_epoch,
            committed_tempo_ratio=self.committed_ratio,
            conf_calibrated=conf,
            hold=hold,
            hold_reason=reason,
            regime=self._regime,
            uncertainty_u=round(self._u, 3),
            hypothesis_entropy=round(self._entropy, 3),
            pos_spread_norm=round(self._spread_n, 3),
            commit_vetoed=vetoed,
            beam_width_used=self.p.beam_width,
        )
        self.regime_log.append({
            "step": self.step_count, "regime": self._regime,
            "u": step.uncertainty_u, "conf": step.conf_calibrated,
            "hold": step.hold,
        })
        return step
