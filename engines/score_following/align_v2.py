"""ViolinSense-Align V2 — 多假设束搜索在线乐谱跟随。

研究定位(V0.5-B): 解决 V0.4 CausalScoreFollower 的五个实证缺陷 —
  1. 速度更新条件 `best_idx > cursor` 在顺序演奏时不成立 → 速度冻结
  2. 末音匹配后 cursor 不递增 → finished 永不触发
  3. 单候选贪心 → 重复旋律定位歧义
  4. 置信度固定 0.95/0.8 → 无真实不确定性度量
  5. 停顿返回下一待匹配位置 → 伴奏超前

数学模型: 在线隐状态 s_t = (i_t, v_t, t_ref), 有限宽度束搜索近似
  p(s_t | y_{1:t}) ∝ p(y_t | s_t) · Σ p(s_t | s_{t-1}) p(s_{t-1} | y_{1:t-1})
观测 y_t = (t_sec, midi | None)。转移: 正常前进 / 漏音跳前 / 重奏回退 /
错音不前进; 观测: 音高匹配代价 + 位置跳转代价。速度由相邻可靠匹配的
beat 差 / 实时差 更新(修复缺陷 1), 与锚点是否前进无关; 回退 / 长暂停 /
结构性跳跃(d_beats > 1.5) 不进入速度样本 — repeat/jump 不污染 EMA。

因果性保证: step() 只消费当前与历史观测; 输出仅依赖已见前缀
(基准 tests 断言改变未来输入不改变历史输出)。

诚实边界: v1 为单声部 MIDI note-on 事件跟随, 不含音频特征; confidence
为束内相对度量(未经校准, 不宣称真实概率)。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from engines.score_following.online_align import ScoreTarget  # AlignmentStep 由 V2 BeamStep 替代

# 状态为纯字符串: tracking/paused/wrong_note/recovered/safety_pause/finished/lost
# (与 V0.4 FollowerState 语义兼容, 不引入 Literal 依赖)/lost


@dataclass
class Hypothesis:
    """单个跟踪假设: 下一期望匹配的乐谱索引 + 自适应速度状态。"""
    score_index: int          # 下一期望匹配的 target 索引(= 最后可靠匹配 + 1)
    last_matched_idx: int     # 最后可靠匹配的 target 索引(报告锚点)
    tempo_ratio: float        # 演奏速度 / 名义速度
    last_match_time: float | None   # 最后可靠匹配的观测时刻
    cum_cost: float           # 累计代价(越低越优)
    consecutive_wrong: int
    matched_beats: float      # 最后可靠匹配的乐谱拍位
    relo_debt: float = 0.0    # 重定位未确认证据债(V2.2 专用; V2.1 恒 0, 语义不变)
    confirm_streak: int = 0   # 连续确认计数(错音归零; 提交门控 P0.1)

    def clone(self) -> "Hypothesis":
        return replace(self)


@dataclass
class BeamStep:
    """单步输出(含连续位置估计 — 区分 最后可靠匹配 vs 连续估计, 修复缺陷 5)。"""
    obs_time_sec: float
    obs_midi: int | None
    score_index: int          # 假设位置(hypothesized — 研究口径)
    score_beats: float        # 最后可靠匹配拍位
    estimated_beats: float    # transport 估计(锚定 committed; 非跟踪/pending 冻结)
    tempo_ratio: float
    state: str
    confidence: float         # 束内相对度量(未校准; pending 时封顶)
    uncertainty: float
    beam_width: int           # 峰值候选数(诊断)
    beam_gap: float = 0.0     # 束内第1/2名代价差(未校准诊断, 截断至 2.0)
    pos_spread: int = 0       # 束内位置候选分布跨度(score_index 差, 诊断)
    # 提交门控(P0.1): committed 才允许驱动伴奏
    committed_index: int = -1     # 已确认位置(伴奏唯一合法锚点)
    committed_beats: float = 0.0
    relocalization_pending: bool = False
    confirmation_count: int = 0
    committed_epoch: int = 0      # 每次正式重定位 +1(调度版本)
    committed_tempo_ratio: float = 1.0   # 已确认速度(调度唯一合法速度输入)


@dataclass
class AlignV2Params:
    beam_width: int = 8
    lookahead: int = 4                # 常规前向窗口
    resync_lookahead: int = 16        # 持续失配时的扩展窗口(小节跳跃恢复)
    lookback: int = 6                 # 回退窗口(重复演奏)
    pitch_error_cost: float = 2.0     # 音高不匹配的基础代价
    octave_cost: float = 0.8          # 八度错(12 半音)部分代价
    jump_cost_per_target: float = 0.3 # 每跳过一个 target 的位置跳转代价
    wrong_note_cost: float = 1.2      # 错音(不前进)观测代价
    tempo_ema_alpha: float = 0.35     # 速度 EMA 系数(新样本权重)
    min_tempo_ratio: float = 0.3
    max_tempo_ratio: float = 3.0
    safety_pause_wrong_limit: int = 4
    resync_after_wrong: int = 6       # 连续错音达到该值 → 扩窗重同步
    max_tempo_dt_sec: float = 2.0     # 速度样本的最大观测间隔(超限=暂停类, 不入 EMA)
    tempo_band_margin: float = 0.9    # 可信速度比带收缩系数(隐含比出带=结构跳跃, 不入 EMA)
    commit_gate: bool = True          # 提交门控开关(False = V2.2 原始研究口径对照)
    commit_confirm_notes: int = 3     # 非局部位置提交所需连续确认数
    pending_cost_margin: float = 3.0  # pending 候选可信度边际(相对 best 代价)


class BeamSearchFollower:
    """多假设在线乐谱跟随器(V2)。因果接口与 V0.4 对齐: 逐观测 step()。"""

    def __init__(
        self,
        targets: list[ScoreTarget],
        nominal_bpm: float = 96.0,
        params: AlignV2Params | None = None,
    ) -> None:
        if not targets:
            raise ValueError("empty score targets — follower needs >= 1 note")
        self.targets = targets
        self.nominal_bpm = max(20.0, nominal_bpm)
        self.p = params or AlignV2Params()
        self.nominal_bps = self.nominal_bpm / 60.0

        init = Hypothesis(
            score_index=0,
            last_matched_idx=-1,      # 尚无可靠匹配(禁止用 -1 索引 targets)
            tempo_ratio=1.0,
            last_match_time=None,
            cum_cost=0.0,
            consecutive_wrong=0,
            matched_beats=targets[0].onset_beats,  # 初始位置 = 乐谱起点
        )
        self.beam: list[Hypothesis] = [init]
        self.peak_beam: int = 1
        self.step_count: int = 0
        self._last_obs_time: float | None = None   # 边界校验用(时间倒退检测)
        # 提交门控状态(P0.1): committed 是伴奏唯一合法锚点
        self.committed_idx: int = -1
        self.committed_time: float | None = None
        self.committed_beats: float = float(self.targets[0].onset_beats)
        self.committed_ratio: float = 1.0
        self.committed_epoch: int = 0
        self.relo_pending: bool = False

    # -- 内部: 单观测下的假设展开 ----------------------------------------

    def _expand(self, hyp: Hypothesis, obs_time: float,
                obs_midi: int | None) -> list[tuple[Hypothesis, float]]:
        """从一个假设出发的合法后继。返回 (新假设, 观测代价) 列表。"""
        out: list[tuple[Hypothesis, float]] = []
        n = len(self.targets)

        # 时间残差(P0-3 修复): 基于假设自身速度与旧锚点计算期望到达间隔,
        # 与实际观测间隔之差(截断式 Huber)计入代价 — 使时序证据真实参与
        # 候选区分(重复旋律中节奏不同的两个假设可被区分)。
        # Temporal residual vs hypothesis tempo (truncated Huber), so rhythm
        # evidence actually participates in candidate discrimination.
        dt_obs = None
        if hyp.last_match_time is not None:
            dt_obs = obs_time - hyp.last_match_time
            beat_step = 1.0 * (60.0 / self.nominal_bpm) / max(hyp.tempo_ratio, 0.3)
            temporal_base = min(2.0, abs(dt_obs - beat_step))
        else:
            temporal_base = 0.0   # 首个观测无时序证据

        # (1) 错音 / 插入音: 观测无法解释 → 不前进, 累计错音代价 + 时序残差;
        # 失配重置确认进度(P0.1: 确认必须由连续有效匹配构成)
        wrong = hyp.clone()
        wrong.cum_cost += self.p.wrong_note_cost + 0.3 * temporal_base
        wrong.consecutive_wrong += 1
        wrong.confirm_streak = 0
        out.append((wrong, self.p.wrong_note_cost))

        # (2) 匹配: 双向窗口 — 前向(正常/漏音) + 回退(重奏恢复), 枚举全部
        #     候选由束代价区分歧义(修复缺陷 3), 跳转按 |Δtarget| 计代价
        hi = min(n, hyp.score_index + self.p.lookahead + 1)
        if hyp.consecutive_wrong >= self.p.resync_after_wrong:
            # 持续失配 → 前向扩窗(小节跳跃恢复); 确定性, 非随机
            hi = min(n, hyp.score_index + self.p.resync_lookahead + 1)
        lo = max(0, hyp.score_index - self.p.lookback)  # 回退窗口(重奏)
        for idx in list(range(lo, hyp.score_index)) + list(range(hyp.score_index, hi)):
            t = self.targets[idx]
            if t.midi != obs_midi:
                continue
            succ = hyp.clone()
            jump = idx - hyp.score_index
            succ.cum_cost += self.p.jump_cost_per_target * abs(jump)
            # 匹配后继的时间残差: 期望间隔按假设速度与目标拍差计算
            # (首次匹配无前锚 → 残差 0)
            if dt_obs is not None:
                prev_beats = (self.targets[hyp.last_matched_idx].onset_beats
                              if hyp.last_matched_idx >= 0 else 0.0)
                expected_dt = (abs(t.onset_beats - prev_beats)
                               * (60.0 / self.nominal_bpm)
                               / max(hyp.tempo_ratio, 0.3))
                temporal_res = min(2.0, abs(dt_obs - expected_dt))
                succ.cum_cost += 0.1 * temporal_res
            succ.score_index = idx + 1          # 匹配后指向下一期望
            succ.last_matched_idx = idx
            succ.matched_beats = t.onset_beats
            succ.consecutive_wrong = 0
            # 确认周期(P0.2 评审): 相邻匹配(±1 步)延续同一确认周期;
            # 结构位移(跳跃/回奏, |Δ|>1)开启新周期 — 旧位置的匹配次数
            # 不得计入新位置确认(长跟踪后回奏不得提前提交)
            if hyp.last_matched_idx >= 0 and abs(idx - hyp.last_matched_idx) <= 1:
                succ.confirm_streak = hyp.confirm_streak + 1
            else:
                succ.confirm_streak = 1

            # 速度更新(V2.2): 隐含速度比判据 — 期望间隔(d_beats×名义拍长/
            # 假设速度)与实际观测间隔之比落在可信演奏比带内才入 EMA。
            # 这统一替代固定 [0.25,1.5] beat 硬窗(Task 2-5): 长音(d_beats=2)
            # 在节奏连续时照常采样; 结构性跳跃(谱面间距大而实时很短 → 隐含比
            # 超带)不入 EMA(Task 2-6); 回退(jump<0)/长暂停(dt_obs 上限)/
            # 首次匹配(无前锚)同前排除。
            # Tempo update (V2.2): implied-ratio band test replaces the fixed
            # beat window — long notes sample normally when rhythmically
            # coherent; structural jumps imply out-of-band ratios and are
            # excluded; backward/pause/first-match exclusions unchanged.
            if hyp.last_match_time is not None and 0 <= jump <= self.p.lookahead:
                dt_obs = obs_time - hyp.last_match_time
                prev_beats = (self.targets[hyp.last_matched_idx].onset_beats
                              if hyp.last_matched_idx >= 0 else 0.0)
                d_beats = t.onset_beats - prev_beats
                if (d_beats > 0 and dt_obs >= 0.02
                        and dt_obs <= self.p.max_tempo_dt_sec):
                    # EMA 采样值必须不含当前估计(实证 51396011: 分母带
                    # tempo_ratio 时不动点=√真值, 96/150 收敛到 1.25);
                    # 当前估计的相干性由绝对比带+跳转门承担。
                    implied = (d_beats * (60.0 / self.nominal_bpm)) / dt_obs
                    band_lo = self.p.min_tempo_ratio * self.p.tempo_band_margin
                    band_hi = self.p.max_tempo_ratio * self.p.tempo_band_margin
                    if band_lo <= implied <= band_hi:
                        succ.tempo_ratio = round(
                            (1 - self.p.tempo_ema_alpha) * hyp.tempo_ratio
                            + self.p.tempo_ema_alpha
                            * min(band_hi, max(band_lo, implied)), 4)
            succ.last_match_time = obs_time   # P0-1 关键修复: 更新时间锚点
            # 重定位证据抵扣(V2.2): 该假设每次音高匹配确认退还 1.0 证据债;
            # V2.1 中恒为 0 — 无行为变化。
            if succ.relo_debt > 0:
                refund = min(1.0, succ.relo_debt)
                succ.relo_debt -= refund
                succ.cum_cost -= refund

            out.append((succ, 0.0))

        # (3) 漏音: 观测为静默(None) → 时间前进, 位置不动(暂停语义)
        if obs_midi is None:
            hold = hyp.clone()
            out.append((hold, 0.0))

        # 演奏结束(修复缺陷 2): 最后一个 target 匹配后 → finished 终态
        if hyp.score_index >= n and obs_midi is not None:
            fin = hyp.clone()
            fin.cum_cost += self.p.wrong_note_cost  # 尾部多余观测按错音计
            out.append((fin, self.p.wrong_note_cost))

        # 重定位候选钩子(V2.2): V2.1 默认空实现 — 局部搜索语义完全不变。
        out.extend(self._relocalization_candidates(hyp, obs_time, obs_midi))
        return out

    def _relocalization_candidates(
        self, hyp: Hypothesis, obs_time: float, obs_midi: int | None
    ) -> list[tuple[Hypothesis, float]]:
        """重定位候选生成钩子(V2.1 默认无; V2.2 覆盖为音高倒排索引扩展)。"""
        return []

    def _finished(self, hyp: Hypothesis) -> bool:
        return hyp.score_index >= len(self.targets)

    # -- 公共因果接口 ------------------------------------------------------

    @property
    def tempo_ratio(self) -> float:
        """当前束最优假设的速度估计(供外部回归断言/展示)。"""
        return self.beam[0].tempo_ratio

    def step(self, obs_time_sec: float, obs_midi: int | None) -> BeamStep:
        """消费一个因果观测, 返回对齐输出。只依赖当前与历史输入。"""
        # 输入边界校验(Task 2-3): 时间必须有限且不倒退, MIDI 音高 0..127。
        # 静默接受非法输入会污染下游伴奏调度 — 直接抛 ValueError。
        if not math.isfinite(obs_time_sec):
            raise ValueError(f"non-finite obs_time_sec: {obs_time_sec}")
        if (self._last_obs_time is not None
                and obs_time_sec < self._last_obs_time - 1e-9):
            raise ValueError(
                f"obs_time went backwards: {obs_time_sec} < {self._last_obs_time}")
        if obs_midi is not None and not 0 <= obs_midi <= 127:
            raise ValueError(f"midi pitch out of [0,127]: {obs_midi}")
        self._last_obs_time = obs_time_sec
        self.step_count += 1

        # 展开: 时间残差在各后继内部直接计入 cum_cost(P0-3 修复 —
        # 残差不再被去重/裁剪丢弃), 无双重计费。
        # Expansion bakes the temporal residual into succ.cum_cost directly
        # (P0-3 fix: the residual is no longer discarded by dedup/prune).
        successors: list[Hypothesis] = []
        for hyp in self.beam:
            for succ, _obs_cost in self._expand(hyp, obs_time_sec, obs_midi):
                successors.append(succ)

        # 去重(Task 2-4) + 束裁剪: 键含速度桶 — 同位置但速度路径不同的
        # 假设不再被无条件合并; 总量仍由 beam_width 约束。
        # Dedup key includes a tempo bucket: same-position hypotheses with
        # different tempo paths survive as distinct candidates (beam width
        # still bounds the total).
        uniq: dict[tuple, Hypothesis] = {}
        for succ in successors:
            # P0.1: 键含时间锚点桶/速度桶/重定位确认状态 — 不同确认进度的
            # 候选不得互相吞并(确认语义一致性)
            key = (succ.score_index, succ.last_matched_idx,
                   succ.consecutive_wrong, round(succ.tempo_ratio, 2),
                   round(succ.last_match_time, 1) if succ.last_match_time is not None else -1.0,
                   succ.relo_debt > 0, min(succ.confirm_streak, 8))
            if key not in uniq or succ.cum_cost < uniq[key].cum_cost:
                uniq[key] = succ
        pruned = sorted(uniq.values(), key=lambda h: (h.cum_cost, h.score_index))
        self.beam = pruned[: self.p.beam_width]
        self.peak_beam = max(self.peak_beam, len(self.beam))
        best = self.beam[0]

        # 提交门控(P0.1): hypothesized ≠ committed — 只有已确认位置允许
        # 驱动伴奏。局部连续(debt=0 且锚点在 committed 前瞻窗内)直接提交
        # (正常跟踪零额外延迟); 远距/未确认候选须连续确认达门槛才提交,
        # 提交时 committed_epoch += 1(正式重定位, 调度版本递增)。
        if not self.p.commit_gate:
            # V2.2 原始研究口径对照: committed 直接跟随 best(transport 有意义)
            self.committed_idx = best.last_matched_idx
            self.committed_time = best.last_match_time
            self.committed_beats = best.matched_beats
            self.committed_ratio = best.tempo_ratio
            self.relo_pending = False
        elif self.p.commit_gate:
            local_cont = (self.committed_idx < 0
                          or self.committed_idx <= best.last_matched_idx
                          <= self.committed_idx + self.p.lookahead)
            if best.relo_debt <= 0 and best.confirm_streak >= 1 and local_cont:
                self.committed_idx = best.last_matched_idx
                self.committed_time = best.last_match_time
                self.committed_beats = best.matched_beats
                self.committed_ratio = best.tempo_ratio
                self.relo_pending = False
            elif (best.relo_debt <= 0
                    and best.confirm_streak >= self.p.commit_confirm_notes):
                self.committed_idx = best.last_matched_idx
                self.committed_time = best.last_match_time
                self.committed_beats = best.matched_beats
                self.committed_ratio = best.tempo_ratio
                self.committed_epoch += 1      # 正式重定位
                self.relo_pending = False
            else:
                # pending = 束中存在未确认的远位候选(P0.1 语义, 51398216 实证):
                # - 局部错音步(候选全局部)不伪装成重定位 → safety_pause 可达
                # - 回奏/跳跃候选(远位+债未清或确认不足)→ 伴奏安全冻结
                # unconfirmed = 证据债未清 或 连续确认未达门槛
                def _far_unconfirmed(h: Hypothesis) -> bool:
                    # 从未匹配的祖先(lmi=-1)与纯滞后错音路径(streak=0,
                    # debt=0)不是重定位候选 — 只有带证据债的生成候选或
                    # 已有≥1次确认的远位假设才算(束 dump 实证 51399817)
                    if self.committed_idx < 0 or h.last_matched_idx < 0:
                        return False
                    forward_local = (self.committed_idx <= h.last_matched_idx
                                     <= self.committed_idx + self.p.lookahead)
                    unconfirmed = (h.relo_debt > 0
                                   or 1 <= h.confirm_streak
                                   < self.p.commit_confirm_notes)
                    if not ((not forward_local) and unconfirmed):
                        return False
                    # 可信度边际: 只统计代价接近 best 的候选
                    return h.cum_cost <= best.cum_cost + self.p.pending_cost_margin

                self.relo_pending = any(_far_unconfirmed(h) for h in self.beam)

        # 状态判定(pending 候选禁止提前 finished — P0.1)
        n = len(self.targets)
        if (best.score_index >= n and self._finished(best)
                and not self.relo_pending and best.relo_debt <= 0):
            state = "finished"
            confidence, uncertainty = 1.0, 0.0
        elif best.consecutive_wrong >= self.p.safety_pause_wrong_limit:
            # 安全暂停优先于重定位探索 — 连续失配达阈值时伴奏必须先停
            state = "safety_pause"
            confidence, uncertainty = 0.3, 0.7
        elif self.relo_pending:
            state = "relocalizing"
            confidence, uncertainty = 0.5, 0.5
        elif obs_midi is None:
            state = "paused"
            confidence, uncertainty = 0.6, 0.4
        elif len(self.beam) > 1 and (self.beam[1].cum_cost - best.cum_cost) < 0.5:
            state = "tracking"   # 束内歧义 → 低置信
            confidence, uncertainty = 0.55, 0.45
        else:
            state = "tracking"
            gap = self.beam[1].cum_cost - best.cum_cost if len(self.beam) > 1 else 2.0
            confidence = max(0.5, min(0.95, 0.6 + 0.1 * gap))
            uncertainty = round(1.0 - confidence, 3)

        # transport 估计(P0.1): 锚定 committed(伴奏唯一合法锚点) — pending
        # 或非跟踪态一律冻结在 committed 锚点。last_match_time 用显式 None
        # 判断(0.0 是合法时刻, or 链会把它当假值吞掉)。
        # Transport estimate anchored at the COMMITTED position; frozen when
        # pending or not tracking.
        if self.committed_idx >= 0:
            anchor_beats = self.targets[self.committed_idx].onset_beats
            if self.committed_time is None:
                elapsed = 0.0
            else:
                elapsed = max(0.0, obs_time_sec - self.committed_time)
            if state == "tracking" and not self.relo_pending:
                est_beats = anchor_beats + self.committed_ratio * self.nominal_bps * elapsed
            else:
                est_beats = anchor_beats
        else:
            est_beats = 0.0
        if state == "finished":
            est_beats = (self.targets[-1].onset_beats
                         + self.targets[-1].duration_beats)

        # 束诊断(Task 2-8): confidence 保持未校准标注; 另附第1/2名代价差
        # 与位置候选分布跨度, 供合奏层做保守等待决策。
        if len(self.beam) > 1:
            beam_gap = min(2.0, self.beam[1].cum_cost - best.cum_cost)
            pos_spread = (max(h.score_index for h in self.beam)
                          - min(h.score_index for h in self.beam))
        else:
            beam_gap, pos_spread = 2.0, 0

        return BeamStep(
            obs_time_sec=round(obs_time_sec, 4),
            obs_midi=obs_midi,
            score_index=best.last_matched_idx if best.last_matched_idx >= 0 else 0,
            score_beats=best.matched_beats,
            estimated_beats=round(est_beats, 3),
            tempo_ratio=best.tempo_ratio,
            state=state,
            confidence=round(confidence, 3),
            uncertainty=uncertainty,
            beam_width=len(self.beam),
            beam_gap=round(beam_gap, 3),
            pos_spread=pos_spread,
            committed_index=self.committed_idx,
            committed_beats=round(self.committed_beats, 3),
            relocalization_pending=self.relo_pending,
            confirmation_count=best.confirm_streak,
            committed_epoch=self.committed_epoch,
            committed_tempo_ratio=self.committed_ratio,
        )
