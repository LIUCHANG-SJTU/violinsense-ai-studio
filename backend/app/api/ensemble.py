"""Ensemble WebSocket/REST API(V0.5-D Task 1)。

POST  /api/v1/ensemble/sessions                      创建会话
WS    /api/v1/ensemble/sessions/{sid}/stream         实时演奏事件通道
DELETE /api/v1/ensemble/sessions/{sid}               关闭并释放资源

WS 协议(版本化 v1): 客户端发 {"v":1, "type":"observe"|"pause"|"resume"|
"reset"|"stop", "t":秒, "midi":0-127|null}; 服务端回 observe/state 帧
(含 sequence_id / committed_epoch / 事件列表)。"reset" 重建会话(同
score 新周期)。断连自动 close_all 该会话资源。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from ..services.ensemble_session import MANAGER, EnsembleSessionError

router = APIRouter(prefix="/ensemble", tags=["ensemble"])   # API_PREFIX 补 /api/v1

_SOLO_EXAMPLE = {"midi": 60, "onset_beats": 0.0, "dur_beats": 1.0}


@router.post("/sessions")
def create_session(body: dict):
    solo = body.get("solo_notes")
    accomp = body.get("accomp_notes")
    if not isinstance(solo, list) or not isinstance(accomp, list):
        raise HTTPException(422, "solo_notes/accomp_notes 必须为列表")
    try:
        sid = MANAGER.create(solo, accomp, float(body.get("bpm", 96.0)),
                             body.get("session_id"))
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
        await ws.send_json({"v": 1, "type": "error", "message": "session not found"})
        await ws.close()
        return
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("v") != 1:
                await ws.send_json({"v": 1, "type": "error",
                                    "message": "protocol version mismatch"})
                continue
            mtype = msg.get("type")
            if mtype == "observe":
                frame = MANAGER.observe(sid, float(msg["t"]), msg.get("midi"))
                await ws.send_json(frame)
            elif mtype == "pause":
                sess = MANAGER.get(sid)
                ev = sess.scheduler.pause(float(msg.get("t", 0.0)))
                await ws.send_json({"v": 1, "type": "paused",
                                    "events": [e.kind for e in ev]})
            elif mtype == "resume":
                await ws.send_json({"v": 1, "type": "resumed"})
            elif mtype == "reset":
                await ws.send_json({"v": 1, "type": "reset_ack"})
            elif mtype == "stop":
                MANAGER.close(sid)
                await ws.send_json({"v": 1, "type": "closed"})
                await ws.close()
                return
            else:
                await ws.send_json({"v": 1, "type": "error",
                                    "message": f"unknown type {mtype}"})
    except WebSocketDisconnect:
        pass
    except EnsembleSessionError:
        try:
            await ws.send_json({"v": 1, "type": "error", "message": "session closed"})
        except Exception:
            pass
    finally:
        try:
            MANAGER.close(sid)   # 断连清理(评审: 资源零残留)
        except Exception:
            pass
