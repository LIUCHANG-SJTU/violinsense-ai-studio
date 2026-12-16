"""Ensemble WebSocket/REST API(V0.5-D 第二轮)。

POST   /api/v1/ensemble/sessions                  创建会话(重复 ID 409)
WS     /api/v1/ensemble/sessions/{sid}/stream     实时通道(服务端先发 ready)
DELETE /api/v1/ensemble/sessions/{sid}            关闭并释放

WS 协议 v1: 服务端 accept 后立即发 {"type":"ready",...}(消除握手双向
等待死锁 — 51401822 TIMEOUT 实证)。控制操作真实改变服务端状态:
pause → PAUSED(观测不得自动恢复)/ resume → RESUME(不补发过期音)/
reset → 重建会话周期 / stop → 终态。断连 finally 清理会话资源。
"""
from __future__ import annotations

import math

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from ..services.ensemble_session import MANAGER, EnsembleSessionError

router = APIRouter(prefix="/ensemble", tags=["ensemble"])   # API_PREFIX 补 /api/v1


@router.post("/sessions")
def create_session(body: dict):
    solo = body.get("solo_notes")
    accomp = body.get("accomp_notes")
    bpm = body.get("bpm", 96.0)
    if body.get("parts"):
        if not isinstance(body["solo_part"], str):
            raise HTTPException(422, "parts 模式需 solo_part")
    else:
        if not isinstance(solo, list) or not isinstance(accomp, list) \
                or not solo or not accomp:
            raise HTTPException(422, "solo_notes/accomp_notes 必须为非空列表")
    if not isinstance(bpm, (int, float)) or not 20.0 <= bpm <= 300.0:
        raise HTTPException(422, f"bpm 越界: {bpm}")
    if not body.get("parts"):
        for arr, name in ((solo, "solo_notes"), (accomp, "accomp_notes")):
            last = -1.0
            for n in arr:
                if not isinstance(n, dict) or "midi" not in n \
                        or "onset_beats" not in n:
                    raise HTTPException(422, f"{name} 条目缺 midi/onset_beats")
                ob = n["onset_beats"]
                if not isinstance(ob, (int, float)) or not math.isfinite(ob) \
                        or ob < 0 or ob <= last:
                    raise HTTPException(422, f"{name} onset 非法或非递增: {ob}")
                last = ob
    sid = body.get("session_id")
    if sid is not None and not MANAGER.available(sid):
        raise HTTPException(409, f"session_id 已存在: {sid}")
    try:
        if body.get("parts"):
            sid = MANAGER.create_from_parts(body["parts"],
                                            body["solo_part"],
                                            float(bpm), sid)
        else:
            sid = MANAGER.create(solo, accomp, float(bpm), sid)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(409, str(e))
    return {"session_id": sid, "protocol": "ensemble.ws.v1"}


@router.delete("/sessions/{sid}")
def close_session(sid: str):
    try:
        MANAGER.close(sid)
    except EnsembleSessionError:
        raise HTTPException(404, "session not found")
    return {"closed": sid}


@router.websocket("/sessions/{sid}/stream")
async def session_stream(ws: WebSocket, sid: str):
    await ws.accept()
    try:
        MANAGER.get(sid)
    except EnsembleSessionError:
        await ws.send_json({"v": 1, "type": "error",
                            "message": "session not found"})
        await ws.close()
        return
    # 握手: 服务端先发 ready(51401822 死锁实证)
    sess = MANAGER.get(sid)
    await ws.send_json({"v": 1, "type": "ready", "session_id": sid,
                        "sequence_id": 0, "epoch": sess.scheduler.epoch,
                        "protocol": "ensemble.ws.v1"})
    conn_open = True
    try:
        while conn_open:
            msg = await ws.receive_json()
            if msg.get("v") != 1:
                await ws.send_json({"v": 1, "type": "error",
                                    "message": "protocol version mismatch"})
                continue
            mtype = msg.get("type")
            if mtype == "observe":
                t = msg.get("t")
                midi = msg.get("midi")
                if not isinstance(t, (int, float)) or not math.isfinite(t) or t < 0:
                    await ws.send_json({"v": 1, "type": "error",
                                        "message": f"非法 t: {t}"})
                    continue
                if midi is not None and not isinstance(midi, int):
                    await ws.send_json({"v": 1, "type": "error",
                                        "message": f"非法 midi: {midi}"})
                    continue
                frame = MANAGER.observe(sid, float(t), midi)
                await ws.send_json(frame)
            elif mtype == "tick":
                await ws.send_json(MANAGER.tick(sid, float(msg.get("t", 0.0))))
            elif mtype == "pause":
                ev = MANAGER.get(sid).scheduler.pause(float(msg.get("t", 0.0)))
                await ws.send_json({"v": 1, "type": "paused",
                                    "scheduler_state": MANAGER.get(sid).scheduler.state,
                                    "events": [_ev_json(e) for e in ev]})
            elif mtype == "resume":
                MANAGER.get(sid).scheduler.resume(float(msg.get("t", 0.0)))
                await ws.send_json({"v": 1, "type": "resumed",
                                    "scheduler_state": MANAGER.get(sid).scheduler.state})
            elif mtype == "reset":
                MANAGER.reset(sid)
                s = MANAGER.get(sid)
                await ws.send_json({"v": 1, "type": "reset_ack",
                                    "session_id": sid, "sequence_id": 0,
                                    "epoch": 0,
                                    "scheduler_state": s.scheduler.state})
            elif mtype == "stop":
                MANAGER.close(sid)
                await ws.send_json({"v": 1, "type": "closed"})
                conn_open = False
            else:
                await ws.send_json({"v": 1, "type": "error",
                                    "message": f"unknown type {mtype}"})
    except WebSocketDisconnect:
        pass
    except (EnsembleSessionError, ValueError) as e:
        try:
            await ws.send_json({"v": 1, "type": "error", "message": str(e)})
        except Exception:
            pass
    finally:
        try:
            MANAGER.close(sid)   # 断连清理(资源零残留)
        except Exception:
            pass


def _ev_json(e) -> dict:
    return {"event_id": e.event_id, "kind": e.kind, "channel": e.chan,
            "key": e.key, "velocity": e.vel, "when_sec": round(e.when_sec, 4),
            "epoch": e.epoch, "note_id": e.note_id, "program": e.program}
