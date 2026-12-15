"""ViolinSense-Align V2.2 — 不确定性引导的自适应重定位。

EN: Uncertainty-Guided Adaptive Relocalization. V2.1 must accumulate
`resync_after_wrong` consecutive mismatches before widening its local
window — too slow for section-level jumps (a 6-note skip exhausts the
scenario before the window expands). V2.2 maintains, in ONE causal beam:
  1. Local continuity hypotheses (V2.1 beam search, semantics unchanged);
  2. Global relocalization candidates from a pitch inverted index
     (O(occurrences) lookup, count bounded — no per-observation full-score
     scan);
  3. Multi-note confirmation: each candidate carries evidence debt
     (relo_confirm_notes); every confirming pitch match refunds 1.0 —
     until the debt clears, the candidate ranks below local continuity,
     so a single wrong note can NEVER trigger a high-confidence jump;
  4. Joint ranking in the same cum_cost space (local tracking naturally
     dominates while it explains the observations);
  5. Tempo hygiene: the landing transition itself never enters the EMA
     (implied-ratio band / backward / lookahead gates, inherited from
     align_v2); subsequent sequential matches resume sampling normally.

ZH: 局部连续假设 + 音高倒排索引全局候选 + 证据债确认 + 联合代价排序 +
速度不受污染。V2.1 保留为固定对照(BeamSearchFollower 原样)。

诚实边界: v1 仍为单声部 MIDI note-on 事件跟随; confidence 未校准;
倒排候选以音高一致为必要条件 — 重复旋律(同音高多解)的重定位依赖后续
音符证据消歧, 该族结果在 Benchmark V2 中单独如实报告。
"""
from __future__ import annotations

from dataclasses import dataclass

from engines.score_following.align_v2 import (
    AlignV2Params,
    BeamSearchFollower,
    BeamStep,
    Hypothesis,
)
from engines.score_following.online_align import ScoreTarget


@dataclass
class AdaptiveRelocParams(AlignV2Params):
    """V2.2 参数: 继承 V2.1 全部参数 + 重定位五参数。"""

    relo_trigger_wrong: int = 2       # 连续失配达此值 → 该假设生成全局候选
    relo_penalty: float = 3.0         # 重定位先验代价(与证据债同量级)
    relo_confirm_notes: int = 3       # 清债所需确认匹配数(= 初始证据债)
    relo_max_candidates: int = 6      # 单步每假设候选上限(复杂度有界)
    relo_distance_cost: float = 0.05  # 每目标弱距离代价(仅打破对称, 不偏好近邻)


class AdaptiveRelocFollower(BeamSearchFollower):
    """V2.2: 局部束搜索 + 有界全局重定位, 统一因果代价空间排序。"""

    def __init__(
        self,
        targets: list[ScoreTarget],
        nominal_bpm: float = 96.0,
        params: AlignV2Params | None = None,
    ) -> None:
        if params is None:
            p: AlignV2Params = AdaptiveRelocParams()
        elif isinstance(params, AdaptiveRelocParams):
            p = params
        else:
            # 传入普通 AlignV2Params → 提升为 AdaptiveRelocParams(公共字段继承)
            from dataclasses import asdict

            p = AdaptiveRelocParams(**asdict(params))
        super().__init__(targets, nominal_bpm, p)
        # 音高倒排索引: midi → 升序 target 索引(候选来源, 查询 O(出现次数))
        self.pitch_index: dict[int, list[int]] = {}
        for i, t in enumerate(self.targets):
            self.pitch_index.setdefault(t.midi, []).append(i)
        self.relo_spawns = 0   # 诊断: 重定位候选生成计数
        self.relo_log: list[dict] = []   # 逐事件谱系(评审 P0.2: 实证不推演)

    def _relocalization_candidates(
        self, hyp: Hypothesis, obs_time: float, obs_midi: int | None
    ) -> list[tuple[Hypothesis, float]]:
        """评审 V2.2 核心: 失配触发的有界全局候选(音高倒排索引)。"""
        if obs_midi is None:
            return []
        if hyp.consecutive_wrong < self.p.relo_trigger_wrong:
            return []
        occ = self.pitch_index.get(obs_midi)
        if not occ:
            return []
        # 局部窗口(前向 lookahead + 回退 lookback)已由常规匹配覆盖 —
        # 重定位只补窗口外候选, 避免与局部假设重复竞争。
        lo = hyp.score_index - self.p.lookback
        hi = hyp.score_index + self.p.lookahead
        cands = [i for i in occ if not lo <= i < hi]
        if not cands:
            return []
        # 有界 + 确定性: 按与当前位置的距离排序取前 K(近邻优先仅用于截断,
        # 不改变代价结构 — 距离项只打破对称)。
        cands.sort(key=lambda i: abs(i - hyp.score_index))
        cands = cands[: self.p.relo_max_candidates]
        out: list[tuple[Hypothesis, float]] = []
        for idx in cands:
            h = hyp.clone()
            t = self.targets[idx]
            h.score_index = idx + 1
            h.last_matched_idx = idx
            h.matched_beats = t.onset_beats
            h.consecutive_wrong = 0
            h.last_match_time = obs_time     # 重着陆锚点; 本转移不入 EMA
            h.relo_debt = float(self.p.relo_confirm_notes)
            h.confirm_streak = 0             # 新候选生命周期从零起算(P0.2)
            h.cum_cost += (self.p.relo_penalty
                           + self.p.relo_distance_cost
                           * abs(idx - hyp.score_index))
            out.append((h, self.p.relo_penalty))
        self.relo_spawns += len(out)
        self.relo_log.append({
            "step": self.step_count,
            "parent_lmi": hyp.last_matched_idx,
            "parent_cw": hyp.consecutive_wrong,
            "parent_streak": hyp.confirm_streak,
            "spawns": list(cands),
        })
        return out

    def step(self, obs_time_sec: float, obs_midi: int | None) -> BeamStep:
        """与 V2.1 同一因果接口; 额外暴露重定位诊断计数。"""
        return super().step(obs_time_sec, obs_midi)
