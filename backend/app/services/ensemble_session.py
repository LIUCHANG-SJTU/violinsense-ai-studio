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


class EnsembleSessionError(KeyError):
    pass


class EnsembleSessionManager:
    """进程内会话注册表(创建/观察/关闭, 上限与清理)。"""

    def __init__(self) -> None:
        self._sessions: dict[str, EnsembleSession] = {}

    def create(self, solo_notes: list[dict], accomp_notes: list[dict],
               bpm: float = 96.0, session_id: str | None = None) -> str:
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
        return sid

    def get(self, sid: str) -> EnsembleSession:
        sess = self._sessions.get(sid)
        if sess is None or sess.closed:
            raise EnsembleSessionError(sid)
        return sess

    def observe(self, sid: str, t_sec: float, midi: int | None) -> dict:
        """单次演奏观测 → Align step → 调度器 → 状态+事件(确定性)。"""
        sess = self.get(sid)
        if sess.observations >= MAX_OBSERVATIONS:
            raise RuntimeError("观测数超上限")
        if sess.closed:
            raise EnsembleSessionError(sid)
        sess.observations += 1
        step = sess.follower.step(t_sec, midi)
        events = sess.scheduler.on_follow(
            committed_beats=step.committed_beats,
            committed_tempo=step.tempo_ratio,
            epoch=step.committed_epoch,
            pending=step.relocalization_pending,
            align_state=step.state,
            now_sec=t_sec,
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
            "tempo_ratio": step.tempo_ratio,
            "estimated_beats": step.estimated_beats,
            "confidence": step.confidence,
            "uncertainty": step.uncertainty,
            "relocalization_pending": step.relocalization_pending,
            "state": step.state,
            "scheduler_state": sess.scheduler.state,
            "events": [{"kind": e.kind, "chan": e.chan, "key": e.key,
                        "vel": e.vel, "note_id": e.note_id}
                       for e in events],
        }

    def close(self, sid: str) -> None:
        sess = self.get(sid)
        sess.scheduler.stop(time.time())
        sess.closed = True
        self._sessions.pop(sid, None)

    def close_all(self) -> None:
        for sid in list(self._sessions):
            self.close(sid)


MANAGER = EnsembleSessionManager()
