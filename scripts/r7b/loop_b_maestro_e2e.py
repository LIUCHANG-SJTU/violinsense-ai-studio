#!/usr/bin/env python
"""R7.0 B 线闭环 (b): AI Maestro → 真实录音分析 → /maestro/feedback → Workspace 归档。

链路(全部真实后端, 无 mock):
  B1 真实录音  真实人声/演奏 WAV(r6 Omni E2E 产物 omni_solo_audio.wav,
              22050Hz/3.0s 真实音频)POST /api/v1/analysis → 真实 DSP
              (CREPE 类音高引擎 extract_pitch)→ analysis_id + pitch_curve。
  B2 教学反馈   由真实 pitch_curve 提取连续 voiced 段 → NoteSeries 列表 →
              POST /maestro/session + POST /maestro/feedback(practice_data,
              tools=["expression_analyze"])→ 断言 source=rules_engine 且
              反馈文本非空(确定性工具编排, 非 LLM 伪造)。
  B3 Workspace  POST /workspace/practice-records(session_meta 含反馈摘要 +
              analysis_ref)→ 201 → GET 回读字段一致。

判定: LOOP_B <STEP> OK/FAIL → LOOP_B_RESULT=PASS/FAIL。

EN: Cross-module loop (b) — real recording analysis feeding the Maestro
deterministic feedback orchestration, then archived as a Workspace practice
record. All inputs are real audio; no fabricated measurements.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8922").rstrip("/")
RECORDING = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(
    "/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_integ2/data/omni_solo_audio.wav")
STEPS: list[tuple[str, str]] = []


def step(name: str, ok: bool, detail: str = "") -> None:
    STEPS.append((name, "OK" if ok else "FAIL"))
    print(f"LOOP_B {name} {'OK' if ok else 'FAIL'} {detail}".rstrip(), flush=True)
    if not ok:
        raise SystemExit(_finish())


def _finish() -> int:
    all_ok = all(s == "OK" for _, s in STEPS)
    print(f"LOOP_B_RESULT={'PASS' if all_ok else 'FAIL'}", flush=True)
    return 0 if all_ok else 1


def http(method: str, path: str, *, data: bytes | None = None,
         headers: dict | None = None, json_body: dict | None = None, timeout: int = 120):
    hdrs = dict(headers or {})
    body = data
    if json_body is not None:
        body = json.dumps(json_body).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{BASE}{path}", data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def multipart(fields: dict[str, str], file_field: tuple[str, str, bytes], boundary: str) -> bytes:
    """极简 multipart 构造(标准库, 不引第三方)。"""
    out: list[bytes] = []
    for name, value in fields.items():
        out.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    fname, ctype, blob = file_field
    out.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{fname}"\r\nContent-Type: {ctype}\r\n\r\n'.encode() + blob + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out)


def pitch_series_from_curve(curve: list[dict], max_series: int = 6) -> list[dict]:
    """真实 pitch_curve → 连续 voiced 段 NoteSeries(与前端 transcriptionParser
    同思想: NaN/null f0 为段边界; 每段 >=2 帧才成系列)。"""
    series: list[dict] = []
    cur_t: list[float] = []
    cur_f: list[float] = []
    for pt in curve:
        f0 = pt.get("f0")
        t = pt.get("time")
        if f0 is None or t is None:
            if len(cur_f) >= 2:
                series.append({"ref_hz": 261.63, "f0_hz": cur_f, "times": cur_t})
            cur_t, cur_f = [], []
            if len(series) >= max_series:
                break
            continue
        cur_t.append(float(t))
        cur_f.append(float(f0))
    if len(cur_f) >= 2 and len(series) < max_series:
        series.append({"ref_hz": 261.63, "f0_hz": cur_f, "times": cur_t})
    return series[:max_series]


def main() -> None:
    tag = uuid.uuid4().hex[:6]

    st, _, _ = http("GET", "/api/v1/health")
    step("B0_HEALTH", st == 200, f"status={st}")

    # ---- B1 real recording analysis (real DSP) ----
    audio = RECORDING.read_bytes()
    boundary = f"----r7bB{tag}"
    mp = multipart(
        {"title": f"R7B loop-b recording {tag}", "recording_type": "phrase",
         "target_note": "A4", "a4_hz": "440"},
        ("omni_solo_audio.wav", "audio/wav", audio), boundary)
    st, _, body = http("POST", "/api/v1/analysis", data=mp,
                       headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                       timeout=180)
    doc = json.loads(body) if st == 200 else {}
    analysis_id = doc.get("analysis_id")
    analysis = doc.get("analysis") or {}
    engine = (analysis.get("meta") or {}).get("engine", "")
    n_frames = (analysis.get("meta") or {}).get("n_frames")
    curve = analysis.get("pitch_curve") or []
    step("B1_ANALYSIS_REAL", st == 200 and bool(analysis_id) and len(curve) > 0,
         f"status={st} analysis_id={analysis_id} engine={engine} "
         f"n_frames={n_frames} curve_points={len(curve)} resp={body[:220]!r}")

    # ---- B2 maestro session + feedback on real measurements ----
    st, _, body = http("POST", "/api/v1/maestro/session",
                       json_body={"label": f"r7b-loop-b-{tag}"})
    sess = json.loads(body) if st == 200 else {}
    session_id = sess.get("session_id")
    step("B2_SESSION", st == 200 and bool(session_id), f"status={st} sid={session_id}")

    series = pitch_series_from_curve(curve)
    step("B2_SERIES_DERIVED", len(series) > 0,
         f"n_series={len(series)} lens={[len(s['f0_hz']) for s in series]}")

    st, _, body = http("POST", "/api/v1/maestro/feedback", json_body={
        "instrument": "violin", "language": "zh", "session_id": session_id,
        "practice_data": {"pitch_series": series, "tools": ["expression_analyze"]},
    }, timeout=180)
    fb = json.loads(body) if st == 200 else {}
    source = fb.get("source", "")
    fb_text = json.dumps(fb.get("feedback") or fb.get("coach") or fb, ensure_ascii=False)
    has_content = len(fb_text) > 80
    step("B2_FEEDBACK", st == 200 and source == "rules_engine" and has_content,
         f"status={st} source={source} keys={list(fb.keys())} chars={len(fb_text)}")
    (Path("/tmp") / f"r7b_loop_b_feedback_{tag}.json").write_text(
        json.dumps(fb, ensure_ascii=False, indent=1))

    # ---- B3 workspace practice-record archive ----
    st, _, body = http("POST", "/api/v1/workspace/practice-records", json_body={
        "user": "r7b_e2e",
        "session_meta": {
            "maestro_session_id": session_id,
            "analysis_id": analysis_id,
            "analysis_engine": engine,
            "source": source,
            "n_series": len(series),
            "n_frames": n_frames,
            "recording": RECORDING.name,
            "loop": "r7b-b",
        },
        "analysis_ref": analysis_id,
    })
    rec = json.loads(body) if st == 201 else {}
    rec_id = rec.get("id")
    step("B3_ARCHIVE_CREATE", st == 201 and bool(rec_id),
         f"status={st} record_id={rec_id}")

    st, _, body = http("GET", f"/api/v1/workspace/practice-records/{rec_id}")
    back = json.loads(body) if st == 200 else {}
    ok = (st == 200 and back.get("analysis_ref") == analysis_id
          and (back.get("session_meta") or {}).get("maestro_session_id") == session_id)
    step("B3_ARCHIVE_ROUNDTRIP", ok, f"status={st} id={back.get('id')}")

    raise SystemExit(_finish())


if __name__ == "__main__":
    main()
