"""Ensemble 会话管理(V0.5-D Task 1)。

单声部演奏输入(midi/None 观测)→ Align V2.2(提交门控)→ Adaptive
Scheduler → 伴奏事件。实时循环不经过 PostgreSQL 队列(评审要求);
本管理器为进程内内存态, 会话数量/观测数设上限, 断连即清理。
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

from engines.accompaniment.scheduler import AccompanimentNote, AdaptiveScheduler
from engines.score_following.align_v22 import AdaptiveRelocFollower, AdaptiveRelocParams
from engines.score_following.online_align import ScoreTarget

MAX_SESSIONS = 32
MAX_OBSERVATIONS = 100000
MAX_NOTES = 5000


@dataclass
class EnsembleSession:
    session_id: str
    follower: AdaptiveRelocFollower
    scheduler: AdaptiveScheduler
    created_at: float
    observations: int = 0
    closed: bool = False
    last_step: object = None
    last_t: float | None = None      # 单调时钟校验(会话相对时间)


class EnsembleSessionError(KeyError):
    pass


class EnsembleSessionManager:
    """进程内会话注册表(创建/观察/关闭, 上限与清理)。"""

    def __init__(self) -> None:
        self._sessions: dict[str, EnsembleSession] = {}

    def available(self, sid: str) -> bool:
        return sid not in self._sessions

    def reset(self, sid: str) -> None:
        """显式重置: 用原乐谱重建 Align+调度器(唯一能离开 STOP 的入口)。"""
        sess = self.get(sid)
        spec = sess.rebuild_spec
        new_sid = self.create(spec["solo"], spec["accomp"], spec["bpm"])
        self._sessions[sid] = self._sessions.pop(new_sid)
        self._sessions[sid].session_id = sid
        # 保留原 session_id 的新周期已就位

    def create_from_parts(self, parts: list[dict], solo_part: str,
                          bpm: float = 96.0,
                          session_id: str | None = None) -> str:
        """MusicIR 多声部接线(P1): parts[].events[](MusicIRDocTS 对齐) →
        solo 声部=Align targets, 其余声部=伴奏时间轴。保留声部/音高/
        时值/力度/program; 单声部演奏输入为 v1 限制(如实标注)。"""
        if not isinstance(parts, list) or not parts:
            raise ValueError("parts 必须为非空列表")
        names = [p.get("part_id") or p.get("name") for p in parts]
        if solo_part not in names:
            raise ValueError(f"演奏声部 {solo_part} 不在乐谱声部 {names} 中")
        solo: list[dict] = []
        accomp: list[dict] = []
        for p in parts:
            pid = p.get("part_id") or p.get("name")
            program = int(p.get("program", 0))
            chan = int(p.get("chan", program % 16))
            for ev in p.get("events", []):
                item = {"midi": int(ev["midi"]),
                        "onset_beats": float(ev["onset_beats"]),
                        "dur_beats": float(ev.get("dur_beats", 1.0)),
                        "velocity": int(ev.get("velocity", 80)),
                        "chan": chan, "program": program}
                if pid == solo_part:
                    solo.append(item)
                else:
                    accomp.append(item)
        if not solo:
            raise ValueError("演奏声部无音符")
        accomp.sort(key=lambda x: (x["chan"], x["onset_beats"]))
        return self.create(solo, accomp, bpm, session_id)

    def create(self, solo_notes: list[dict], accomp_notes: list[dict],
               bpm: float = 96.0, session_id: str | None = None) -> str:
        if session_id is not None and session_id in self._sessions:
            raise ValueError(f"session_id 已存在: {session_id}")
        if len(self._sessions) >= MAX_SESSIONS:
            raise RuntimeError(f"会话数超上限 {MAX_SESSIONS}")
        if not solo_notes or not accomp_notes:
            raise ValueError("solo_notes 与 accomp_notes 均不可为空")
        if len(solo_notes) > MAX_NOTES or len(accomp_notes) > MAX_NOTES:
            raise ValueError(f"音符数超上限 {MAX_NOTES}")

        def _targets(notes):
            return [ScoreTarget(f"n{i}", int(n["midi"]), float(n["onset_beats"]),
                                float(n.get("dur_beats", 1.0)))
                    for i, n in enumerate(notes)]

        def _accomp(notes):
            return [AccompanimentNote(float(n["onset_beats"]), int(n["midi"]),
                                      float(n.get("dur_beats", 1.0)),
                                      int(n.get("chan", 0)),
                                      int(n.get("program", 0)),
                                      int(n.get("velocity", 80)))
                    for i, n in enumerate(notes)]

        sid = session_id or uuid.uuid4().hex[:12]
        follower = AdaptiveRelocFollower(_targets(solo_notes), nominal_bpm=bpm)
        scheduler = AdaptiveScheduler(_accomp(accomp_notes), nominal_bpm=bpm)
        self._sessions[sid] = EnsembleSession(
            session_id=sid, follower=follower, scheduler=scheduler,
            created_at=time.time())
        self._sessions[sid].rebuild_spec = {"solo": solo_notes,
                                            "accomp": accomp_notes, "bpm": bpm}
        return sid

    def get(self, sid: str) -> EnsembleSession:
        sess = self._sessions.get(sid)
        if sess is None or sess.closed:
            raise EnsembleSessionError(sid)
        return sess

    def observe(self, sid: str, t_sec: float, midi: int | None) -> dict:
        """单次演奏观测 → Align step → 调度器 → 状态+事件(确定性)。

        committed-only 契约: 调度器只消费 committed_* 字段与明确状态/
        安全信号(tentative tempo 不得驱动伴奏时钟 — 评审 1.4)。
        """
        sess = self.get(sid)
        if sess.observations >= MAX_OBSERVATIONS:
            raise RuntimeError("观测数超上限")
        if sess.closed:
            raise EnsembleSessionError(sid)
        if midi is not None and not 0 <= midi <= 127:
            raise ValueError(f"midi 越界: {midi}")
        if sess.last_t is not None and t_sec < sess.last_t - 1e-9:
            raise ValueError(f"会话时钟倒退: {t_sec} < {sess.last_t}")
        sess.last_t = t_sec
        sess.observations += 1
        step = sess.follower.step(t_sec, midi)
        events = sess.scheduler.on_follow(
            committed_beats=step.committed_beats,
            committed_tempo=step.committed_tempo_ratio,
            epoch=step.committed_epoch,
            pending=step.relocalization_pending,
            align_state=step.state,
            now_sec=t_sec,
            committed_valid=step.committed_index >= 0,
        )
        sess.last_step = step
        return {
            "type": "state",
            "session_id": sid,
            "sequence_id": sess.observations,
            "hypothesized_index": step.score_index,
            "committed_index": step.committed_index,
            "committed_beats": step.committed_beats,
            "committed_epoch": step.committed_epoch,
            "committed_tempo_ratio": step.committed_tempo_ratio,
            "tempo_ratio": step.tempo_ratio,
            "estimated_beats": step.estimated_beats,
            "confidence": step.confidence,
            "uncertainty": step.uncertainty,
            "relocalization_pending": step.relocalization_pending,
            "state": step.state,
            "scheduler_state": sess.scheduler.state,
            "events": [{"event_id": e.event_id, "kind": e.kind,
                        "channel": e.chan, "key": e.key, "velocity": e.vel,
                        "when_sec": round(e.when_sec, 4),
                        "epoch": e.epoch, "note_id": e.note_id,
                        "program": e.program}
                       for e in events],
        }

    def tick(self, sid: str, now_sec: float) -> dict:
        """服务端时钟推进(前端 setInterval 驱动 WS tick 消息): 无新观测
        时已确定音符仍按时间执行。"""
        sess = self.get(sid)
        events = sess.scheduler.tick(now_sec)
        st = sess.scheduler.state
        return {"type": "tick", "session_id": sid, "scheduler_state": st,
                "events": [{"event_id": e.event_id, "kind": e.kind,
                            "channel": e.chan, "key": e.key,
                            "velocity": e.vel,
                            "when_sec": round(e.when_sec, 4),
                            "epoch": e.epoch, "note_id": e.note_id,
                            "program": e.program}
                           for e in events]}

    def close(self, sid: str) -> None:
        sess = self.get(sid)
        sess.scheduler.stop(time.time())
        sess.closed = True
        self._sessions.pop(sid, None)

    def close_all(self) -> None:
        for sid in list(self._sessions):
            self.close(sid)


MANAGER = EnsembleSessionManager()
