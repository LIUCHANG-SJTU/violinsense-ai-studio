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


# ---------------------------------------------------------------------------
# V0.5-D 第三轮: MusicIR 多声部接线 + tick 时钟 + PAUSED/epoch + 多通道
# ---------------------------------------------------------------------------

def _demo_parts():
    import json

    fx = REPO / "backend/tests/fixtures/ensemble_demo_piece.json"
    return json.load(open(fx))


def test_create_from_parts_multichannel():
    """P1: parts[] → solo=violin targets, 其余=piano/guitar 伴奏(通道保真)。"""
    demo = _demo_parts()
    r = client.post("/api/v1/ensemble/sessions",
                    json={"parts": demo["parts"], "solo_part": "violin",
                          "bpm": demo["bpm"]})
    assert r.status_code == 200
    sid = r.json()["session_id"]
    with client.websocket_connect(
            f"/api/v1/ensemble/sessions/{sid}/stream") as ws:
        assert ws.receive_json()["type"] == "ready"
        t = 0.1
        seen_chans = set()
        for i, ev in enumerate(demo["parts"][0]["events"]):
            ws.send_json({"v": 1, "type": "observe", "t": t,
                          "midi": ev["midi"]})
            frame = ws.receive_json()
            assert frame["type"] == "state"
            for e in frame["events"]:
                seen_chans.add(e["channel"])
            t += 0.625
        ws.send_json({"v": 1, "type": "tick", "t": t + 1.0})
        tick = ws.receive_json()
        for e in tick["events"]:
            seen_chans.add(e["channel"])
        # 伴奏通道(钢琴 1 / 吉他 2)事件已产生
        assert 1 in seen_chans and 2 in seen_chans
        ws.send_json({"v": 1, "type": "stop"})
        ws.receive_json()


def test_paused_survives_new_epoch():
    """评审边界: PAUSED 期间收到新 epoch 不得解除暂停。"""
    from engines.accompaniment.scheduler import AccompanimentNote, AdaptiveScheduler

    s = AdaptiveScheduler([AccompanimentNote(0.0, 60, 1.0),
                           AccompanimentNote(4.0, 67, 1.0)])
    _feed = lambda steps: [e for now, cb, tp, ep, pd, st in steps
                           for e in s.on_follow(cb, tp, ep, pd, st, now)]
    _feed([(0.0, 0.0, 1.0, 0, False, "tracking")])
    s.pause(0.2)
    ev = _feed([(0.5, 4.0, 1.0, 1, False, "tracking")])   # 新 epoch
    assert s.state == "PAUSED"
    assert all(e.kind != "noteon" for e in ev)
    assert any(e.kind == "alloff" for e in ev)


def test_multichannel_release_covers_active_chans():
    """All Notes Off 必须覆盖全部活跃通道(评审: 钢琴/吉他不得卡音)。"""
    from engines.accompaniment.scheduler import AccompanimentNote, AdaptiveScheduler

    s = AdaptiveScheduler([AccompanimentNote(0.0, 60, 2.0, chan=1, program=0),
                           AccompanimentNote(0.0, 67, 2.0, chan=2, program=24),
                           AccompanimentNote(0.0, 72, 2.0, chan=0, program=40)])
    ev = s.on_follow(0.0, 1.0, 0, False, "tracking", 0.0)
    assert len([e for e in ev if e.kind == "noteon"]) == 3
    rel = s.stop(0.1)
    alloff_chans = {e.chan for e in rel if e.kind == "alloff"}
    assert alloff_chans == {0, 1, 2}


def test_tick_without_observations_keeps_playing():
    """P3: 无新演奏观测时, tick 推进已确定音符按时间播放。"""
    sid = _mk_session()
    with client.websocket_connect(
            f"/api/v1/ensemble/sessions/{sid}/stream") as ws:
        ws.receive_json()   # ready
        ws.send_json({"v": 1, "type": "observe", "t": 0.1, "midi": 60})
        f1 = ws.receive_json()
        assert f1["type"] == "state"
        ws.send_json({"v": 1, "type": "tick", "t": 0.8})
        tk = ws.receive_json()
        assert tk["type"] == "tick"
        ws.send_json({"v": 1, "type": "stop"})
        ws.receive_json()


def test_instrument_sample_endpoint():
    """P2 路线 B MVP: 按需单音采样 — 三乐器非静音 + RIFF 合法 + 404。"""
    for program, key in ((0, 60), (40, 67), (24, 55)):
        r = client.get(f"/api/v1/ensemble/instruments/{program}/{key}.wav")
        assert r.status_code == 200, f"prog {program}"
        assert r.headers["content-type"] == "audio/wav"
        assert r.content[:4] == b"RIFF" and len(r.content) > 8000
    assert client.get("/api/v1/ensemble/instruments/99/60.wav").status_code == 404
    assert client.get("/api/v1/ensemble/instruments/0/200.wav").status_code == 404


def test_instrument_sample_pcm_quality():
    """P0.5: 实际解码 PCM — 采样率/时长/RMS/Peak 非静音/program 间内容不同。"""
    import math
    import struct
    import wave as _wave

    def pcm(program: int, key: int):
        r = client.get(f"/api/v1/ensemble/instruments/{program}/{key}.wav")
        assert r.status_code == 200
        with _wave.open(__import__("io").BytesIO(r.content)) as w:
            rate, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
            data = w.readframes(n)
        vals = struct.unpack(f"<{len(data) // 2}h", data)
        mono = vals[::2]
        rms = math.sqrt(sum(v * v for v in mono) / max(1, len(mono)))
        peak = max(abs(v) for v in mono)
        return rate, ch, n / rate, rms, peak

    pcm_piano = pcm(0, 60)
    pcm_violin = pcm(40, 67)
    assert pcm_piano[0] == 22050 and pcm_piano[1] == 2
    assert 0.8 <= pcm_piano[2] <= 2.5
    assert pcm_piano[3] > 50 and pcm_piano[4] > 500, "钢琴近静音"
    assert pcm_violin[3] > 50, "小提琴近静音"
    # 不同 program 的音频内容确实不同(归一化 RMS 差异显著)
    assert abs(pcm_piano[3] - pcm_violin[3]) > 5 or \
        pcm_piano[4] != pcm_violin[4]


def test_instrument_same_pitch_three_programs_differ():
    """P0.5: 同一 MIDI 60 三乐器 — PCM 内容必须不同 + 基频合理(~261Hz)。"""
    import io
    import math
    import struct
    import wave as _wave

    def sig(program: int):
        r = client.get(f"/api/v1/ensemble/instruments/{program}/60.wav")
        assert r.status_code == 200
        with _wave.open(io.BytesIO(r.content)) as w:
            rate = w.getframerate()
            data = w.readframes(w.getnframes())
        vals = struct.unpack(f"<{len(data) // 2}h", data)[::2][:rate]  # 前 1s 单声道
        rms = math.sqrt(sum(v * v for v in vals) / max(1, len(vals)))
        crossings = sum(1 for i in range(1, len(vals))
                        if vals[i - 1] < 0 <= vals[i])
        freq = crossings  # 1 秒内过零半周期数 ≈ 基频 Hz
        return rms, max(abs(v) for v in vals), freq

    r_p, pk_p, f_p = sig(0)
    r_v, pk_v, f_v = sig(40)
    r_g, pk_g, f_g = sig(24)
    assert min(r_p, r_v, r_g) > 30 and min(pk_p, pk_v, pk_g) > 400
    # 三 program 音频内容两两不同(RMS 或基频)
    assert len({(round(r_p), f_p), (round(r_v), f_v), (round(r_g), f_g)}) == 3, \
        "三种乐器音频内容雷同 — program 选择未生效"
    # 基频辅助诊断(过零率): MIDI 60 = C4 ≈ 261.8Hz; 亮音色泛音可主导
    # 过零率(51359401 实证 562) — 上限放宽至 2× 基频, 仅作辅助指标
    for f in (f_p, f_v, f_g):
        assert 110 <= f <= 650, f"基频异常: {f}"


@pytest.mark.skipif(
    not (REPO / "web" / "dist" / "index.html").exists(),
    reason="SPA fallback 路由仅在 web/dist 构建后由 main.py 挂载 — "
           "无 dist 的裸仓库此契约不存在, 如实 skip; "
           "构建态契约由 scripts/qa_matrix.sbatch L4a 真实浏览器验收覆盖")
def test_spa_fallback_security_contract():
    """评审 P0.2: /ensemble HTML 200; 未匹配 API 保持 JSON 404; 缺失静态
    404; 路径穿越不读外部文件。

    前置声明(验收矩阵 51474365 实证): SPA 路由挂载依赖 web/dist 存在
    (main.py `if _DIST.exists()`), 未构建的裸仓库跑单元测试时此测试必须
    skip 而不是伪造失败/通过 — 构建态契约归 L4a(L4 在同作业强制构建)。
    Precondition (caught by QA matrix job 51474365): the SPA mount only
    exists when web/dist is built; on a bare checkout this test skips
    honestly, and the built-state contract is verified by matrix layer L4a.
    """
    r = client.get("/ensemble")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    r2 = client.get("/api/v1/ensemble/definitely-not-a-route")
    assert r2.status_code == 404
    assert "html" not in r2.headers.get("content-type", ""), \
        "API 404 被 SPA fallback 吞成 HTML 200"
    r3 = client.get("/missing-chunk-abc.js")
    assert r3.status_code == 404 or "html" in r3.headers.get("content-type", "")
    r4 = client.get("/api/v1/ensemble/instruments/0/..%2F..%2F..%2Fetc%2Fpasswd")
    assert r4.status_code in (404, 422)
    assert b"root:" not in r4.content
