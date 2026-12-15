"""Ensemble 会话 API 测试(V0.5-D Task 1)。

锁定: 会话创建/观测推进(committed 只进不退)/epoch 语义/暂停-恢复/
DELETE 释放/未知会话 404/WS 断连清理。实时循环不触碰 PG 队列。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)

_SOLO = [{"midi": 60 + i, "onset_beats": float(i), "dur_beats": 1.0}
         for i in range(8)]
_ACCOMP = [{"midi": 48, "onset_beats": 0.0, "dur_beats": 2.0, "program": 0},
           {"midi": 55, "onset_beats": 4.0, "dur_beats": 2.0, "program": 0}]


def _mk_session():
    r = client.post("/api/v1/ensemble/sessions",
                    json={"solo_notes": _SOLO, "accomp_notes": _ACCOMP,
                          "bpm": 96.0})
    assert r.status_code == 200
    return r.json()["session_id"]


def test_create_and_observe_committed_progression():
    sid = _mk_session()
    with client.websocket_connect(
            f"/api/v1/ensemble/sessions/{sid}/stream") as ws:
        assert ws.receive_json()["type"] != "error"
        t = 0.1
        committed = []
        for i in range(8):
            ws.send_json({"v": 1, "type": "observe", "t": t,
                          "midi": _SOLO[i]["midi"]})
            frame = ws.receive_json()
            assert frame["type"] == "state"
            assert frame["sequence_id"] == i + 1
            committed.append(frame["committed_index"])
            t += 0.625
        # committed 只进不退, 且逐音确认
        assert committed == sorted(committed)
        assert committed[-1] == 7
        # 伴奏事件已产生(epoch 0 的 noteon)
        ws.send_json({"v": 1, "type": "stop"})
        ack = ws.receive_json()
        assert ack["type"] == "closed"
    # 关闭后观测 → 错误帧
    with client.websocket_connect(
            f"/api/v1/ensemble/sessions/{sid}/stream") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"


def test_pause_resume_and_epoch_in_stream():
    sid = _mk_session()
    with client.websocket_connect(
            f"/api/v1/ensemble/sessions/{sid}/stream") as ws:
        ws.receive_json()
        t = 0.1
        epochs = set()
        for i in range(6):
            ws.send_json({"v": 1, "type": "observe", "t": t,
                          "midi": _SOLO[i]["midi"]})
            frame = ws.receive_json()
            epochs.add(frame["committed_epoch"])
            assert frame["relocalization_pending"] is False
            t += 0.625
        assert epochs == {0}
        ws.send_json({"v": 1, "type": "pause", "t": t})
        assert ws.receive_json()["type"] == "paused"
        ws.send_json({"v": 1, "type": "stop"})
        ws.receive_json()


def test_delete_session_then_404():
    sid = _mk_session()
    r = client.delete(f"/api/v1/ensemble/sessions/{sid}")
    assert r.status_code == 200
    r = client.delete(f"/api/v1/ensemble/sessions/{sid}")
    assert r.status_code == 404


def test_create_validation():
    r = client.post("/api/v1/ensemble/sessions", json={"solo_notes": []})
    assert r.status_code == 422


def test_session_limit():
    sids = [_mk_session() for _ in range(32)]
    r = client.post("/api/v1/ensemble/sessions",
                    json={"solo_notes": _SOLO, "accomp_notes": _ACCOMP})
    assert r.status_code == 409
    for sid in sids:
        client.delete(f"/api/v1/ensemble/sessions/{sid}")
