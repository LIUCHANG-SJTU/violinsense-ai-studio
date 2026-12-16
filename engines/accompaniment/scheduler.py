"""ViolinSense-Ensemble — Adaptive Scheduler(第二版: 事件队列 + tick 时钟)。

评审实证修复(上一版缺陷):
  - P0-A 未来音符登记后永不发声 → 统一事件队列(planned→queued→
    sounding→completed 四态), tick(now) 处理全部到期事件, 不依赖
    用户是否继续产生观测
  - P0-B 无连续相位校正 → 单一时间轴状态(beat/sec 锚 + tempo),
    每次确认观测修正相位(大偏差重锚/小偏差渐进), 已排队事件不动
    (避免重复与漏音)
  - P0-C 暂停自动恢复/STOP 被新 epoch 解除 → PAUSED 为用户显式态
    (tracking 观测不得自动恢复); STOP 为终态(新 epoch 不复活);
    只有显式 resume()/reset() 能重启
  - 谱尾结束策略: 已排队事件自然播完, 不因最后一个 Note On 被匹配
    而截断尾音; tick(now=None→最后时间) 处理剩余事件

确定性: 同观测序列 + 同 tick 序列 → 同事件序列(虚拟时钟可回放,
禁止混用 wall clock)。
"""
from __future__ import annotations

from dataclasses import dataclass

STATE_FOLLOW = "FOLLOW"
STATE_DRAINING = "DRAINING"    # 自然收尾: 合法伴奏尾音播完后转 STOP
STATE_WAITING = "WAITING"      # 尚无任何已确认位置(首音未确认)
STATE_HOLD = "HOLD"            # 自动保持(证据不足)
STATE_PAUSED = "PAUSED"        # 用户显式暂停(观测不得自动恢复)
STATE_RELOCALIZE = "RELOCALIZE"
STATE_RESUME = "RESUME"
STATE_STOP = "STOP"

_HOLD_AUTO = {"paused", "safety_pause", "relocalizing"}
MAX_RENDER_NOTE_EVENTS = 100000


@dataclass
class AccompanimentEvent:
    """调度器输出事件(kind: noteon/noteoff/alloff/pedal_off/cancel)。"""
    kind: str
    chan: int
    key: int
    vel: int = 0
    when_sec: float = 0.0     # 预定执行时刻(会话单调时钟)
    epoch: int = 0
    note_id: int = -1
    program: int = 0
    event_id: int = -1        # 调度器内部自增(消费端去重)

    def __post_init__(self) -> None:
        if self.kind not in ("noteon", "noteoff", "alloff", "pedal_off", "cancel"):
            raise ValueError(f"bad event kind: {self.kind}")
        if not 0 <= self.chan <= 15 or not 0 <= self.key <= 127:
            raise ValueError("chan/key 越界")
        if not 0 <= self.vel <= 127:
            raise ValueError(f"velocity 越界: {self.vel}")


@dataclass
class AccompanimentNote:
    onset_beats: float
    midi: int
    dur_beats: float
    chan: int = 0
    program: int = 0
    velocity: int = 80
    note_id: int = -1

    def __post_init__(self) -> None:
        if not 0 <= self.midi <= 127:
            raise ValueError(f"midi 越界: {self.midi}")
        if self.dur_beats <= 0:
            raise ValueError(f"dur_beats 必须为正: {self.dur_beats}")
        if self.onset_beats < 0:
            raise ValueError(f"onset_beats 必须非负: {self.onset_beats}")
        if not 0 <= self.chan <= 15 or not 0 <= self.program <= 127:
            raise ValueError("chan/program 越界")


class AdaptiveScheduler:
    """确定性伴奏调度器: 事件队列 + 单一时间轴 + 状态机。"""

    def __init__(self, notes: list[AccompanimentNote],
                 nominal_bpm: float = 96.0,
                 lookahead_sec: float = 1.5,
                 tempo_ema_alpha: float = 0.3) -> None:
        if not notes:
            raise ValueError("empty accompaniment notes")
        if not 20.0 <= float(nominal_bpm) <= 300.0:
            raise ValueError(f"nominal_bpm 越界: {nominal_bpm}")
        if not 0.1 <= float(lookahead_sec) <= 30.0:
            raise ValueError(f"lookahead_sec 越界: {lookahead_sec}")
        for i, n in enumerate(notes):
            if n.note_id < 0:
                n.note_id = i
        self.notes = sorted(notes, key=lambda x: (x.onset_beats, x.note_id))
        self.nominal_bpm = float(nominal_bpm)
        self.nominal_bps = self.nominal_bpm / 60.0
        self.lookahead_sec = float(lookahead_sec)
        self.tempo_ema_alpha = tempo_ema_alpha

        self.state: str = STATE_RESUME
        self.epoch: int = 0
        self.tempo_ratio: float = 1.0
        # 单一时间轴: committed beat 锚 + 其会话时刻(每次确认观测修正)
        self.anchor_beat: float = 0.0
        self.anchor_sec: float | None = None
        self._queue: list[tuple[float, int, AccompanimentEvent]] = []  # (due, seq, ev)
        self._sounding: set[int] = set()      # 已发 Note On 未收 Off 的音符
        self._played_ids: set[int] = set()    # Note On 已实际发声的音符
        self._sounding_chan: dict[int, int] = {}   # note_id → chan(多声部释放)
        self._pedal_chans: set[int] = set()   # 踏板踩下的通道
        self._planned_idx: int = 0            # 下一个待排音符指针
        self._seq: int = 0
        self._last_tick: float | None = None
        self._event_count = 0

    # -- 内部 ---------------------------------------------------------------

    def _emit(self, ev: AccompanimentEvent) -> AccompanimentEvent:
        self._seq += 1
        ev.event_id = self._seq
        return ev

    def _beat_to_sec(self, beat: float) -> float:
        return self.anchor_sec + (beat - self.anchor_beat) * 60.0 \
            / self.nominal_bpm / max(self.tempo_ratio, 0.1)

    def _plan_within_horizon(self, now_sec: float) -> None:
        """PLANNED → QUEUED: 前瞻窗内的音符生成 noteon+noteoff 队列项。"""
        horizon = now_sec + self.lookahead_sec
        while self._planned_idx < len(self.notes):
            n = self.notes[self._planned_idx]
            on_sec = self._beat_to_sec(n.onset_beats)
            if on_sec > horizon:
                break
            self._planned_idx += 1
            if on_sec < now_sec - 1e-9:
                continue               # 原点之前的过期音符不补发
            off_sec = on_sec + n.dur_beats * 60.0 / self.nominal_bpm \
                / max(self.tempo_ratio, 0.1)
            self._queue.append((on_sec, self._seq + 1, self._emit(
                AccompanimentEvent("noteon", n.chan, n.midi, n.velocity,
                                   when_sec=on_sec, epoch=self.epoch,
                                   note_id=n.note_id, program=n.program))))
            self._queue.append((off_sec, self._seq + 1, self._emit(
                AccompanimentEvent("noteoff", n.chan, n.midi,
                                   when_sec=off_sec, epoch=self.epoch,
                                   note_id=n.note_id, program=n.program))))
        self._queue.sort(key=lambda x: (x[0], x[1]))

    def _drain_due(self, now_sec: float) -> list[AccompanimentEvent]:
        """弹出全部到期事件(时间顺序; 队列按 due 排序)。"""
        out: list[AccompanimentEvent] = []
        while self._queue and self._queue[0][0] <= now_sec:
            _, _, ev = self._queue.pop(0)
            out.append(ev)
            if ev.kind == "noteon":
                self._sounding.add(ev.note_id)
                self._played_ids.add(ev.note_id)
                self._sounding_chan[ev.note_id] = ev.chan
            elif ev.kind == "noteoff":
                self._sounding.discard(ev.note_id)
                self._sounding_chan.pop(ev.note_id, None)
            elif ev.kind == "cc" and ev.key == 64:
                (self._pedal_chans.add if ev.value >= 64
                 else self._pedal_chans.discard)(ev.chan)
            self._event_count += 1
            if self._event_count > MAX_RENDER_NOTE_EVENTS:
                raise RuntimeError("调度事件数超上限(损坏的观测流?)")
        return out

    def _flush_and_release(self, now_sec: float) -> list[AccompanimentEvent]:
        """作废全部未执行事件 + 按活跃通道 All Notes Off + 踏板释放
        (评审 P3: 多声部不得卡音 — 覆盖全部有音符在响/排队过的通道)。"""
        canceled = [ev for _, _, ev in self._queue]
        self._queue.clear()
        chans = sorted({e.chan for e in canceled} | set(self._sounding_chan.values()))
        out: list[AccompanimentEvent] = []
        for c in chans or [0]:
            out.append(self._emit(AccompanimentEvent("alloff", c, 0,
                                                     when_sec=now_sec,
                                                     epoch=self.epoch)))
        for c in sorted(self._pedal_chans):
            out.append(self._emit(AccompanimentEvent("pedal_off", c, 64,
                                                     when_sec=now_sec,
                                                     epoch=self.epoch)))
        self._pedal_chans.clear()
        self._sounding.clear()
        self._sounding_chan.clear()
        for ev in canceled:
            ev.kind = "cancel"         # 作废标记(消费端可审计)
            out.append(ev)
        return out

    # -- 公共接口 ------------------------------------------------------------

    def tick(self, now_sec: float) -> list[AccompanimentEvent]:
        """时钟推进: 不依赖新观测 — 处理全部到期事件(单调时钟)。
        PAUSED/WAITING 静默; HOLD 只放行已发声音符的 Off(评审 1.1)。"""
        if self.state in (STATE_PAUSED, STATE_WAITING) or self.anchor_sec is None:
            return []
        if self._last_tick is not None and now_sec < self._last_tick - 1e-9:
            raise ValueError(f"时钟倒退: {now_sec} < {self._last_tick}")
        self._last_tick = now_sec
        if self.state == STATE_DRAINING:
            # 合法曲尾继续排入(锚点冻结线性外推), 播尽自动 STOP
            self._plan_within_horizon(now_sec)
            ev = self._drain_due(now_sec)
            if not self._queue and self._planned_idx >= len(self.notes):
                self.state = STATE_STOP    # 全谱已执行, 生命周期已随 Off 清空
            return ev
        if self.state in (STATE_STOP, STATE_HOLD):
            # STOP/HOLD: 只放行已发声音符的合法 Off(立即停止/自动等待),
            # 不规划任何新事件
            self._queue = [q for q in self._queue
                           if q[2].kind == "noteoff" and q[2].note_id in self._sounding]
            return self._drain_due(now_sec)
        self._plan_within_horizon(now_sec)
        return self._drain_due(now_sec)

    def on_follow(self, committed_beats: float, committed_tempo: float,
                  epoch: int, pending: bool, align_state: str,
                  now_sec: float, committed_valid: bool = True
                  ) -> list[AccompanimentEvent]:
        """消费一次 Align 确认输出(committed-only 契约), 返回到期事件。"""
        if self.state == STATE_STOP:
            return []                  # 终态: 新 epoch 不得复活
        if self._last_tick is not None and now_sec < self._last_tick - 1e-9:
            raise ValueError(f"时钟倒退: {now_sec} < {self._last_tick}")
        self._last_tick = now_sec
        out: list[AccompanimentEvent] = []
        # committed-only 契约(评审 1.2): 无任何已确认位置 → WAITING,
        # 不建伴奏原点, 持续 tick 不发声
        if not committed_valid:
            self.state = STATE_WAITING
            return []

        # epoch 变化 → 取消旧版本, 等待新锚(RELOCALIZE)
        # (用户 PAUSED 期间收到新 epoch: 旧声部照常清空, 但状态保持 PAUSED
        #  — 评审边界: 暂停不被 epoch 解除)
        if epoch != self.epoch:
            self.epoch = epoch
            was_paused = self.state == STATE_PAUSED
            out += self._flush_and_release(now_sec)
            if was_paused:
                self._planned_idx = 0
                return out                      # 保持 PAUSED, 不重锚不恢复
            self.state = STATE_RELOCALIZE
            self.anchor_sec = None
            self._planned_idx = 0

        # 速度平滑(committed tempo EMA)
        a = self.tempo_ema_alpha
        self.tempo_ratio = round((1 - a) * self.tempo_ratio
                                 + a * max(0.1, committed_tempo), 4)

        # 相位修正: 预测 beat 与 committed 之差 — 大偏差重锚/小偏差渐进
        if self.anchor_sec is not None:
            predicted = self.anchor_beat + (now_sec - self.anchor_sec) \
                * self.nominal_bps * max(self.tempo_ratio, 0.1)
            err = committed_beats - predicted
            if abs(err) > 0.25:
                self.anchor_beat, self.anchor_sec = committed_beats, now_sec
            else:
                self.anchor_beat = predicted + err * 0.5
                self.anchor_sec = now_sec
        else:
            # 新锚(RELOCALIZE 后/首次): 过期音符不补发 — 指针跳至首个
            # onset_beats ≥ committed_beats 的音符
            while self._planned_idx < len(self.notes) \
                    and self.notes[self._planned_idx].onset_beats < committed_beats:
                self._planned_idx += 1
            self.anchor_beat, self.anchor_sec = committed_beats, now_sec

        # 状态判定: STOP > PAUSED > HOLD(自动) > RELOCALIZE/RESUME > FOLLOW
        if align_state == "finished":
            # 谱尾语义(评审 1.1): DRAINING — 合法曲尾伴奏事件照常执行,
            # 队列清空后自动转 STOP; 主动 stop() 才是立即取消
            self.state = STATE_DRAINING
            return out
        if self.state == STATE_PAUSED:
            return out                  # 用户暂停: 观测不得触发任何调度
        if align_state in _HOLD_AUTO or pending:
            if self.state not in (STATE_PAUSED, STATE_HOLD):
                self.state = STATE_HOLD
                # 未来不确定事件作废: 未发声的 noteon 及其配对 off 移除;
                # _planned_idx 回退到首个未发声音符(恢复后不丢音, 评审 1.1)
                self._queue = [q for q in self._queue
                               if q[2].kind != "noteon"
                               and q[2].note_id in self._sounding]
                self._rewind_planned()
        elif self.state == STATE_RELOCALIZE:
            self.state = STATE_RESUME
        elif self.state == STATE_RESUME:
            self.state = STATE_FOLLOW
        elif self.state != STATE_STOP and self.state != STATE_PAUSED:
            self.state = STATE_FOLLOW

        # HOLD/STOP 禁止规划 — 否则 purge 后同一调用又把作废事件排回
        # (评审"堆队列过滤不变量"指出的顺序缺陷, 51457723 实证丢音)
        if self.state not in (STATE_HOLD, STATE_STOP):
            self._plan_within_horizon(now_sec)
        out += self._drain_due(now_sec)
        return out

    def _rewind_planned(self) -> None:
        """HOLD/pause 后回退计划指针到首个未实际发声的音符(不丢音)。"""
        for i, n in enumerate(self.notes):
            if n.note_id not in self._played_ids:
                self._planned_idx = i
                return
        self._planned_idx = len(self.notes)

    def pause(self, now_sec: float) -> list[AccompanimentEvent]:
        """用户显式暂停: 清声部+作废队列+指针回退; 观测不得自动恢复。"""
        if self.state == STATE_STOP:
            return []
        self.state = STATE_PAUSED
        ev = self._flush_and_release(now_sec)
        self._rewind_planned()
        return ev

    def resume(self, now_sec: float) -> list[AccompanimentEvent]:
        """显式恢复: 回到 RESUME(下一次 on_follow 重建节拍同步)。"""
        if self.state == STATE_STOP:
            return []
        self.state = STATE_RESUME
        return []

    def reset(self, now_sec: float = 0.0) -> list[AccompanimentEvent]:
        """显式重置: 唯一能从任何状态(含 STOP)重启的入口。"""
        self.state = STATE_RESUME
        self.epoch = 0
        self.tempo_ratio = 1.0
        self.anchor_sec = None
        self.anchor_beat = 0.0
        self._queue.clear()
        self._planned_idx = 0
        self._last_tick = None
        return [self._emit(AccompanimentEvent("alloff", 0, 0,
                                              when_sec=now_sec, epoch=0))]

    def stop(self, now_sec: float) -> list[AccompanimentEvent]:
        """会话终态: 清声部; 此后 tick/on_follow/新 epoch 一律静默。"""
        ev = self._flush_and_release(now_sec)
        self.state = STATE_STOP
        return ev
