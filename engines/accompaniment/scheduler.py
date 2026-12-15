"""ViolinSense-Ensemble — Uncertainty-Aware Adaptive Accompaniment Scheduler.

研究定位(V0.5-D Task 2): 基于不确定性的闭环伴奏策略。只消费
committed position 与 committed tempo(伴奏唯一合法输入)——绝依据
best 假设触发真实音符(评审硬性规则)。

状态机: FOLLOW / HOLD / RELOCALIZE / RESUME / STOP
  FOLLOW      稳定跟随: 按 committed 前瞻调度
  HOLD        证据不足(pending/paused/safety/relocalizing): 不启新音,
              已发声音符的 Note Off 照常(自然收尾)
  RELOCALIZE  committed_epoch 变化: 取消旧 epoch 未奏事件, All Notes
              Off + 踏板释放, 等待新锚
  RESUME      新 epoch 首次 on_follow: 重建节拍原点
  STOP        结束/用户停止: 全部释放

调度规则: 有界前瞻(不无限堆积)/平滑速度(EMA)/epoch 取消/Note On-Off
配对/停止与断连零残留。确定性: 同观测序列 → 同事件序列(可重放)。
"""
from __future__ import annotations

from dataclasses import dataclass, field

STATE_FOLLOW = "FOLLOW"
STATE_HOLD = "HOLD"
STATE_RELOCALIZE = "RELOCALIZE"
STATE_RESUME = "RESUME"
STATE_STOP = "STOP"

_HOLD_STATES = {"paused", "safety_pause", "relocalizing"}


@dataclass
class AccompanimentEvent:
    """调度器输出: 会话时钟下的伴奏 MIDI 事件(note_id 用于 On/Off 配对)。"""
    kind: str            # "noteon" | "noteoff" | "alloff" | "pedal_off"
    chan: int
    key: int
    vel: int = 0
    when_sec: float = 0.0
    epoch: int = 0
    note_id: int = -1

    def __post_init__(self) -> None:
        if self.kind not in ("noteon", "noteoff", "alloff", "pedal_off"):
            raise ValueError(f"bad event kind: {self.kind}")
        if not 0 <= self.chan <= 15 or not 0 <= self.key <= 127:
            raise ValueError("chan/key 越界")
        if not 0 <= self.vel <= 127:
            raise ValueError(f"velocity 越界: {self.vel}")


@dataclass
class AccompanimentNote:
    """伴奏乐谱音符: onset_beats 驱动调度; (chan, program) 同声部固定。"""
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


class AdaptiveScheduler:
    """确定性伴奏调度器: 输入 Align 逐步输出 → 输出伴奏 MIDI 事件序列。"""

    def __init__(self, notes: list[AccompanimentNote],
                 nominal_bpm: float = 96.0,
                 lookahead_sec: float = 1.5,
                 tempo_ema_alpha: float = 0.3) -> None:
        if not notes:
            raise ValueError("empty accompaniment notes")
        for i, n in enumerate(notes):
            if n.note_id < 0:
                n.note_id = i
        self.notes = sorted(notes, key=lambda x: (x.onset_beats, x.note_id))
        self.nominal_bpm = max(20.0, nominal_bpm)
        self.lookahead_sec = max(0.1, lookahead_sec)
        self.tempo_ema_alpha = tempo_ema_alpha
        self.state: str = STATE_RESUME      # 首次 on_follow 建立原点
        self.epoch: int = 0
        self.tempo_ratio: float = 1.0
        self._origin_sec: float | None = None    # committed 锚点的会话时刻
        self._origin_beats: float = 0.0
        self._scheduled: set[int] = set()        # 已调度 note_id(按 epoch)
        self._sounding: dict[int, tuple[int, int]] = {}  # note_id→(chan,key)
        self._pedal_down: bool = False
        self._next_noteoff: list[tuple[float, int]] = []  # (due_sec, note_id)

    # -- 内部 ---------------------------------------------------------------

    def _reset_voice(self, now_sec: float) -> list[AccompanimentEvent]:
        """清空声部: All Notes Off + 踏板释放 + 待发事件作废。"""
        self._scheduled.clear()
        self._sounding.clear()
        self._next_noteoff.clear()
        out = [AccompanimentEvent("alloff", 0, 0, when_sec=now_sec,
                                  epoch=self.epoch)]
        if self._pedal_down:
            out.append(AccompanimentEvent("pedal_off", 0, 64, when_sec=now_sec,
                                          epoch=self.epoch))
            self._pedal_down = False
        return out

    def _note_time(self, onset_beats: float) -> float:
        """会话时钟下的预计音符时刻(由 committed 原点+平滑速度推算)。"""
        assert self._origin_sec is not None
        spb = 60.0 / self.nominal_bpm / max(self.tempo_ratio, 0.1)
        return self._origin_sec + (onset_beats - self._origin_beats) * spb

    # -- 公共因果接口 ---------------------------------------------------------

    def on_follow(self, committed_beats: float, committed_tempo: float,
                  epoch: int, pending: bool, align_state: str,
                  now_sec: float) -> list[AccompanimentEvent]:
        """消费一次 Align 输出(只允许 committed 字段), 返回到期事件。"""
        out: list[AccompanimentEvent] = []
        # epoch 变化 → RELOCALIZE: 作废旧调度, 清声部
        if epoch != self.epoch:
            self.epoch = epoch
            out += self._reset_voice(now_sec)
            self.state = STATE_RELOCALIZE
            self._origin_sec = None        # 等新锚建立节拍同步
        # 速度平滑(EMA)
        a = self.tempo_ema_alpha
        self.tempo_ratio = round((1 - a) * self.tempo_ratio
                                 + a * max(0.1, committed_tempo), 4)
        # 建立原点(首次/重定位后): 过去音符标记为已调度(不补发)
        if self._origin_sec is None:
            self._origin_sec = now_sec
            self._origin_beats = committed_beats
            self._scheduled |= {n.note_id for n in self.notes
                                if n.onset_beats < committed_beats}
            if self.state == STATE_RELOCALIZE:
                self.state = STATE_RESUME
            elif self.state in (STATE_STOP,):
                return out

        # 状态判定
        if align_state == "finished":
            self.state = STATE_STOP
            out += self._reset_voice(now_sec)
            return out
        if pending or align_state in _HOLD_STATES:
            self.state = STATE_HOLD
        elif self.state in (STATE_HOLD, STATE_RESUME, STATE_RELOCALIZE):
            self.state = STATE_FOLLOW
        elif self.state != STATE_STOP:
            self.state = STATE_FOLLOW

        # 到期的 Note Off 总是执行(已发声音符自然收尾 — HOLD 不吞 Off)
        due_offs = [x for x in self._next_noteoff if x[0] <= now_sec]
        self._next_noteoff = [x for x in self._next_noteoff if x[0] > now_sec]
        for due_sec, nid in due_offs:
            chan, key = self._sounding.pop(nid, (0, 0))
            out.append(AccompanimentEvent("noteoff", chan, key,
                                          when_sec=now_sec, epoch=self.epoch,
                                          note_id=nid))

        # 新音符调度: 仅 FOLLOW(committed 驱动, 有界前瞻)
        if self.state == STATE_FOLLOW:
            horizon = now_sec + self.lookahead_sec
            for n in self.notes:
                if n.note_id in self._scheduled:
                    continue
                t = self._note_time(n.onset_beats)
                if t > horizon:
                    break                   # 有界前瞻: 后续更远, 直接停
                if t > now_sec:
                    # 未来事件先登记(未到不发声; epoch 取消即作废)
                    self._scheduled.add(n.note_id)
                    self._next_noteoff.append(
                        (t + n.dur_beats * 60.0 / self.nominal_bpm
                         / max(self.tempo_ratio, 0.1), n.note_id))
                    continue
                # 已到期 → 立即发声
                self._scheduled.add(n.note_id)
                out.append(AccompanimentEvent(
                    "noteon", n.chan, n.midi, n.velocity,
                    when_sec=now_sec, epoch=self.epoch, note_id=n.note_id))
                self._sounding[n.note_id] = (n.chan, n.midi)
                self._next_noteoff.append(
                    (now_sec + n.dur_beats * 60.0 / self.nominal_bpm
                     / max(self.tempo_ratio, 0.1), n.note_id))
        return out

    def pause(self, now_sec: float) -> list[AccompanimentEvent]:
        """用户暂停: 全部释放, 状态 HOLD(恢复由 resume 显式触发)。"""
        self.state = STATE_HOLD
        return self._reset_voice(now_sec)

    def stop(self, now_sec: float) -> list[AccompanimentEvent]:
        """会话停止: 全部释放, 终态(此后 on_follow 不再调度)。"""
        self.state = STATE_STOP
        return self._reset_voice(now_sec)
