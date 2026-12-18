#!/usr/bin/env python
"""R7.0 B 线闭环 (c): Smart Score → 编配(/score/arrange)→ 乐谱导出 → Ensemble 加载。

链路(全部真实后端, 无 mock):
  C1 乐谱导入   真实双声部 MIDI(pretty_midi 现场生成, 即"用户上传的乐谱文件")
              → POST /score/import(midi_base64)→ MusicIR 文档。
  C2 编配      POST /score/arrange(target_instrument=violin)→ arranged_musicir
              + 引擎 report(engines/score 或 arrange 真实求解)。
  C3 乐谱导出   POST /score/convert target=musicxml → MusicXML 文本断言
              (<score-partwise / part-list / note 计数); target=midi_base64 →
              解码 MThd 头断言。
  C4 Ensemble  由 arranged_musicir 提取 solo 音符 + 低音伴奏(确定性派生)→
              POST /ensemble/sessions → WebSocket /stream 收 {"type":"ready"}
              → DELETE 关闭。

判定: LOOP_C <STEP> OK/FAIL → LOOP_C_RESULT=PASS/FAIL。

EN: Cross-module loop (c) — import a real two-voice MIDI, arrange for violin
via the score engine, export MusicXML/MIDI, then load the arranged notes into
an Adaptive Ensemble session over the real WebSocket protocol.
"""
from __future__ import annotations

import base64
import io
import json
import sys
import urllib.error
import urllib.request
import uuid

import pretty_midi

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8923").rstrip("/")
STEPS: list[tuple[str, str]] = []


def step(name: str, ok: bool, detail: str = "") -> None:
    STEPS.append((name, "OK" if ok else "FAIL"))
    print(f"LOOP_C {name} {'OK' if ok else 'FAIL'} {detail}".rstrip(), flush=True)
    if not ok:
        raise SystemExit(_finish())


def _finish() -> int:
    all_ok = all(s == "OK" for _, s in STEPS)
    print(f"LOOP_C_RESULT={'PASS' if all_ok else 'FAIL'}", flush=True)
    return 0 if all_ok else 1


def http(method: str, path: str, *, json_body: dict | None = None, timeout: int = 120):
    hdrs = {}
    body = None
    if json_body is not None:
        body = json.dumps(json_body).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{BASE}{path}", data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def make_two_voice_midi() -> bytes:
    """真实双声部 MIDI(小提琴旋律 + 大提琴低音)— Smart Score 导入源。"""
    pm = pretty_midi.PrettyMIDI(initial_tempo=96.0)
    beat = 60.0 / 96.0
    mel = pretty_midi.Instrument(program=40, name="Violin")
    for i, m in enumerate([72, 74, 76, 77, 79, 81, 83, 84]):
        mel.notes.append(pretty_midi.Note(velocity=84, pitch=m,
                                          start=i * beat, end=(i + 1) * beat))
    bass = pretty_midi.Instrument(program=42, name="Cello")
    for i in range(4):
        pitch = 48 if i % 2 == 0 else 52
        bass.notes.append(pretty_midi.Note(velocity=64, pitch=pitch,
                                           start=2 * i * beat, end=(2 * i + 2) * beat))
    pm.instruments.extend([mel, bass])
    buf = io.BytesIO()
    pm.write(buf)
    return buf.getvalue()


def notes_from_musicir(doc: dict) -> list[dict]:
    out = []
    for part in doc.get("parts", []):
        for ev in part.get("events", []):
            if ev.get("kind", "note") == "note" and ev.get("midi") is not None:
                out.append({"midi": int(ev["midi"]),
                            "onset_beats": float(ev["onset_beats"]),
                            "dur_beats": float(ev.get("duration_beats", 1.0))})
    return out


def main() -> None:
    tag = uuid.uuid4().hex[:6]

    st, _, _ = http("GET", "/api/v1/health")
    step("C0_HEALTH", st == 200, f"status={st}")

    # ---- C1 Smart Score import (real MIDI file → MusicIR) ----
    midi_bytes = make_two_voice_midi()
    st, _, body = http("POST", "/api/v1/score/import", json_body={
        "format": "midi_base64",
        "content": base64.b64encode(midi_bytes).decode("ascii"),
        "title": f"R7B loop-c two-voice {tag}",
    })
    doc = json.loads(body) if st == 200 else {}
    musicir = doc.get("musicir") or {}
    n_events = sum(len(p.get("events", [])) for p in musicir.get("parts", []))
    step("C1_SCORE_IMPORT", st == 200 and n_events > 0,
         f"status={st} parts={len(musicir.get('parts', []))} events={n_events}")

    # ---- C2 arrange for violin (real engine) ----
    st, _, body = http("POST", "/api/v1/score/arrange", json_body={
        "musicir": musicir, "target_instrument": "violin", "mode": "faithful"})
    arr = json.loads(body) if st == 200 else {}
    arranged = arr.get("arranged_musicir") or {}
    report = arr.get("report") or {}
    n_arr = sum(len(p.get("events", [])) for p in arranged.get("parts", []))
    step("C2_ARRANGE", st == 200 and n_arr > 0,
         f"status={st} arranged_events={n_arr} report_keys={list(report.keys())[:6]}")

    # ---- C3 score export (MusicXML + MIDI) ----
    st, _, body = http("POST", "/api/v1/score/convert",
                       json_body={"musicir": arranged, "target_format": "musicxml"})
    xml = json.loads(body).get("content", "") if st == 200 else ""
    ok = (st == 200 and "<score-partwise" in xml and "<part-list" in xml
          and xml.count("<note") >= n_arr)
    step("C3_EXPORT_MUSICXML", ok,
         f"status={st} chars={len(xml)} note_tags={xml.count('<note')}")

    st, _, body = http("POST", "/api/v1/score/convert",
                       json_body={"musicir": arranged, "target_format": "midi_base64"})
    conv = json.loads(body) if st == 200 else {}
    raw = base64.b64decode(conv.get("content", "")) if conv.get("content") else b""
    ok = (st == 200 and raw[:4] == b"MThd"
          and conv.get("byte_length") == len(raw) and len(raw) > 100)
    step("C3_EXPORT_MIDI", ok, f"status={st} bytes={len(raw)} magic={raw[:4]!r}")

    # ---- C4 ensemble load with the arranged notes ----
    solo = sorted(notes_from_musicir(arranged), key=lambda n: n["onset_beats"])
    # 伴奏: 独奏每音下移两个八度、时值加倍(确定性派生, onset 严格递增)
    accomp: list[dict] = []
    last_onset = -1.0
    for i, n in enumerate(solo[:16]):
        onset = float(i)  # 每拍一个低音支撑, 严格递增
        if onset <= last_onset:
            continue
        accomp.append({"midi": max(36, n["midi"] - 24),
                       "onset_beats": onset, "dur_beats": 2.0})
        last_onset = onset
    st, _, body = http("POST", "/api/v1/ensemble/sessions", json_body={
        "solo_notes": solo, "accomp_notes": accomp, "bpm": 96.0})
    sess = json.loads(body) if st == 200 else {}
    sid = sess.get("session_id")
    ok = st == 200 and bool(sid) and sess.get("protocol") == "ensemble.ws.v1"
    step("C4_ENSEMBLE_CREATE", ok, f"status={st} sid={sid} n_solo={len(solo)} n_accomp={len(accomp)}")

    ws_ok, ready = False, {}
    try:
        import asyncio
        import websockets

        async def _ready() -> dict:
            async with websockets.connect(
                    BASE.replace("http", "ws") + f"/api/v1/ensemble/sessions/{sid}/stream",
                    open_timeout=10) as ws:
                return json.loads(await asyncio.wait_for(ws.recv(), timeout=10))

        ready = asyncio.run(_ready())
        ws_ok = ready.get("type") == "ready"
    except Exception as exc:  # noqa: BLE001 — 细节入日志
        ready = {"error": str(exc)[:200]}
    step("C4_ENSEMBLE_WS_READY", ws_ok, f"ready={json.dumps(ready)[:160]}")

    st, _, body = http("DELETE", f"/api/v1/ensemble/sessions/{sid}")
    # 断连即清理是服务端既有语义(ensemble.py 文档): WS 测试断开后会话多半
    # 已被 finally 清理 → 404 属预期; 200 = 显式关闭成功。两者都算通过。
    # Disconnect-cleanup is documented server behavior: the WS close above
    # already tears the session down (404), or it is still open (200). Both pass.
    step("C4_ENSEMBLE_CLOSE", st in (200, 404),
         f"status={st} resp={body[:120]!r}")

    raise SystemExit(_finish())


if __name__ == "__main__":
    main()
