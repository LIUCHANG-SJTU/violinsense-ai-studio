"""修正速度估计的贪心跟随(消融臂 V04_greedy_tempofix)。

EN: V0.4 single-candidate greedy follower with the corrected tempo EMA —
an ablation arm that isolates "EMA correction itself" from "multi-hypothesis
search" (review requirement: distinguish structural gains from fix-level
gains). Inherits ALL V0.4 window/backtrack/pause semantics; only the tempo
update condition is replaced (the original `best_idx > cursor` is always
false under sequential play → frozen tempo).
ZH: V0.4 单候选贪心 + 与 V2 相同的隐含比带速度 EMA。继承 V0.4 全部
窗口/回退/暂停语义, 仅替换速度更新条件; V0.4 内部带缺陷的速度更新
(跳奏时才触发)被显式撤销, 保证该臂 = 纯"贪心 + 正确 EMA"。
"""
from __future__ import annotations

from engines.score_following.online_align import CausalScoreFollower


class GreedyTempoFixed(CausalScoreFollower):
    """消融臂 2: 单候选贪心 + 正确速度 EMA(不引入任何多假设机制)。"""

    def __init__(self, targets, nominal_bpm: float = 96.0, **kw) -> None:
        super().__init__(targets, nominal_bpm, **kw)
        # 与 V2.2 判据同参数: 隐含比带 = [min,max]×0.9, dt ∈ [0.02, 2.0]s
        self._alpha = 0.35
        self._max_dt = 2.0
        self._band_lo = 0.3 * 0.9
        self._band_hi = 3.0 * 0.9

    def step(self, obs_time_sec: float, obs_midi):  # type: ignore[override]
        pre_cursor = self.cursor            # 指向"下一期望匹配"(= 上次匹配+1)
        pre_match_time = self.last_match_time
        pre_ratio = self.tempo_ratio
        out = super().step(obs_time_sec, obs_midi)

        updated = False
        if (obs_midi is not None
                and out.state in ("tracking", "recovered")
                and pre_match_time is not None):
            matched_idx = out.score_index   # V0.4 返回本次匹配索引(report_idx)
            prev_idx = pre_cursor - 1       # 上一次匹配索引
            if prev_idx >= 0 and matched_idx > prev_idx:
                dt_obs = obs_time_sec - pre_match_time
                d_beats = (self.targets[matched_idx].onset_beats
                           - self.targets[prev_idx].onset_beats)
                if d_beats > 0 and 0.02 <= dt_obs <= self._max_dt:
                    # 采样值不含当前估计(不动点=√真值陷阱, 见 align_v2 同注)
                    implied = (d_beats * (60.0 / self.nominal_bpm)) / dt_obs
                    if self._band_lo <= implied <= self._band_hi:
                        self.tempo_ratio = round(
                            (1 - self._alpha) * pre_ratio
                            + self._alpha
                            * min(self._band_hi, max(self._band_lo, implied)), 4)
                        updated = True
        if not updated:
            # 撤销 V0.4 内部带缺陷的速度更新(仅跳奏触发) — 臂纯净性
            self.tempo_ratio = pre_ratio
        out.tempo_ratio = self.tempo_ratio
        return out
