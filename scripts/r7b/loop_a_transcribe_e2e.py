#!/usr/bin/env python
"""R7.0 B 线闭环 (a): 生成音频 → 下载 → Workspace 保存 → Smart Score 转谱。

链路(全部真实后端 API, 作业私有 PG + loopback uvicorn + 常驻 Basic Pitch
worker; 无任何 mock/伪造):
  A1 生成    POST /score-studio-ext/render-audio(FluidSynth 离线真实渲染,
             SoundFont 真采样)→ WAV 字节。
             注: PI R7.0 约束"不跑 ACE/Omni worker", ACE-Step 生成腿记
             NOT_RUN — 音源改用产品自有的真实离线渲染通道, 音频字节真实
             (RIFF 头 + FluidSynth 引擎响应头), 不是占位/正弦假音频。
  A2 下载    渲染即下载(attachment 响应), 保存本地并计算 sha256。
  A3 转谱    POST /api/v1/transcribe(multipart WAV)→ 持久队列 →
             Basic Pitch ONNX worker(真实推理)→ succeeded + n_notes>0。
  A4 MIDI    GET /api/v1/transcription/{id}/midi → MThd 头校验。
  A5 Workspace POST /api/v1/workspace/assets(kind=generation, file_ref 指向
             内容寻址上传文件)→ GET /assets/{id}/file 字节逐一比对。

判定: 每步打印 LOOP_A <STEP> OK/FAIL; 全部通过 → LOOP_A_RESULT=PASS,
任一步失败 → FAIL(退出码 1)。诚实四态, 不弱化判据。

EN: Cross-module loop (a) for R7.0 line B — generate → download → workspace
save → Smart Score transcription, all against a real backend (job-private PG,
loopback uvicorn, resident Basic Pitch worker). The ACE-Step leg is NOT_RUN
per PI constraint (no ACE/Omni workers in this line); the audio source is the
product's own real offline FluidSynth render channel.
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8921").rstrip("/")
OUT_DIR = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/tmp")
POLL_TIMEOUT_S = 600
STEPS: list[tuple[str, str]] = []  # (step, status)


def step(name: str, ok: bool, detail: str = "") -> None:
    tag = "OK" if ok else "FAIL"
    STEPS.append((name, tag))
    print(f"LOOP_A {name} {tag} {detail}".rstrip(), flush=True)
    if not ok:
        raise SystemExit(_finish())


def _finish() -> int:
    all_ok = all(s == "OK" for _, s in STEPS)
    verdict = "PASS" if all_ok else "FAIL"
    print(f"LOOP_A_RESULT={verdict}", flush=True)
    return 0 if all_ok else 1


def http(method: str, path: str, *, data: bytes | None = None,
         headers: dict | None = None, json_body: dict | None = None,
         timeout: int = 120):
    """最小 HTTP 客户端(标准库; 返回 (status, headers, bytes))。"""
    url = f"{BASE}{path}"
    hdrs = dict(headers or {})
    body = data
    if json_body is not None:
        body = json.dumps(json_body).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def musicir_seed() -> dict:
    """确定性小乐谱(C 大调音阶 + 长音, 2 声部) — 真实 MusicIR v0.1 结构。"""
    notes = [72, 74, 76, 77, 79, 81, 83, 84]
    events = [
        {
            "event_id": f"ev_{i + 1}", "kind": "note", "measure": i // 4 + 1,
            "onset_beats": float(i), "duration_beats": 1.0, "voice": 1,
            "midi": m, "pitch_name": None, "velocity": 80,
        }
        for i, m in enumerate(notes)
    ]
    bass_events = [
        {
            "event_id": f"evb_{i + 1}", "kind": "note", "measure": i // 2 + 1,
            "onset_beats": float(2 * i), "duration_beats": 2.0, "voice": 2,
            "midi": 48 + (0 if i % 2 == 0 else 4), "velocity": 64,
        }
        for i in range(4)
    ]
    return {
        "id": f"r7b_loop_a_{uuid.uuid4().hex[:8]}",
        "title": "R7B Loop A render seed",
        "tempo_bpm": 96.0,
        "parts": [
            {"part_id": "P1", "name": "Violin", "instrument": "violin",
             "midi_program": 40, "events": events},
            {"part_id": "P2", "name": "Cello", "instrument": "cello",
             "clef": "bass", "midi_program": 42, "events": bass_events},
        ],
        "provenance": {"source_format": "synthetic", "source_name": "r7b-loop-a",
                       "license": "CC0-1.0"},
    }


def main() -> None:
    tag = uuid.uuid4().hex[:6]
    # ---- A0 health ----
    st, _, body = http("GET", "/api/v1/health")
    step("A0_HEALTH", st == 200, f"status={st}")

    # ---- A1 generate (real offline FluidSynth render; ACE leg NOT_RUN) ----
    print("LOOP_A NOTE ACE_STEP_LEG=NOT_RUN (PI R7.0 约束: 本线不跑 ACE/Omni worker; "
          "音源=产品自有 FluidSynth 离线真实渲染)", flush=True)
    st, hdr, wav = http("POST", "/api/v1/score-studio-ext/render-audio",
                        json_body={"musicir": musicir_seed(), "tempo_bpm": 96.0},
                        timeout=180)
    ok = (st == 200 and len(wav) > 50000 and wav[:4] == b"RIFF")
    engine = hdr.get("x-render-engine", "")
    step("A1_GENERATE_RENDER", ok,
         f"status={st} bytes={len(wav)} engine={engine}")
    wav_sha = hashlib.sha256(wav).hexdigest()

    # ---- A2 download to local artifact ----
    out = OUT_DIR / f"r7b_loop_a_render_{tag}.wav"
    out.write_bytes(wav)
    roundtrip = out.read_bytes() == wav
    step("A2_DOWNLOAD", roundtrip and out.is_file() and len(wav) > 50000,
         f"path={out} sha256={wav_sha[:16]} bytes={len(wav)}")

    # ---- A3 Smart Score transcription (real Basic Pitch worker) ----
    boundary = f"----r7b{tag}"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="instrument"\r\n\r\nauto\r\n'.encode(),
        (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
         f'filename="{out.name}"\r\nContent-Type: audio/wav\r\n\r\n').encode()
        + wav + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    mp = b"".join(parts)
    st, _, body = http("POST", "/api/v1/transcribe", data=mp,
                       headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                       timeout=120)
    try:
        accepted = json.loads(body)
    except Exception:
        accepted = {}
    job_id = accepted.get("job_id")
    step("A3_TRANSCRIBE_SUBMIT", st == 200 and bool(job_id),
         f"status={st} job_id={job_id} resp={body[:160]!r}")

    deadline = time.time() + POLL_TIMEOUT_S
    status, n_notes = None, None
    while time.time() < deadline:
        time.sleep(3)
        st, _, body = http("GET", f"/api/v1/transcription/{job_id}")
        if st != 200:
            continue
        doc = json.loads(body)
        if doc.get("status") != status:
            print(f"LOOP_A A3_POLL status={doc.get('status')}", flush=True)
            status = doc.get("status")
        if status == "succeeded":
            n_notes = (doc.get("result") or {}).get("n_notes")
            break
        if status == "failed":
            break
    step("A3_TRANSCRIBE_SUCCEEDED", status == "succeeded" and (n_notes or 0) > 0,
         f"final={status} n_notes={n_notes}")

    # ---- A4 MIDI artifact ----
    st, _, midi = http("GET", f"/api/v1/transcription/{job_id}/midi")
    ok = st == 200 and midi[:4] == b"MThd" and len(midi) > 100
    step("A4_MIDI_DOWNLOAD", ok, f"status={st} bytes={len(midi)} magic={midi[:4]!r}")

    # ---- A5 Workspace save + controlled file roundtrip ----
    # 内容寻址上传文件相对 DATA_DIR 的路径(与 storage.save_upload 一致):
    # audio/YYYYMM/<sha24>.wav — 该文件由 /transcribe 落盘(真实通道, 非测试直写)。
    month = time.strftime("%Y%m", time.gmtime())
    file_ref = f"audio/{month}/{wav_sha[:24]}.wav"
    st, _, body = http("POST", "/api/v1/workspace/assets", json_body={
        "owner": "r7b_e2e",
        "kind": "generation",
        "title": f"R7B loop-a render {tag}",
        "meta": {"render_engine": engine, "wav_sha256": wav_sha,
                 "bytes": len(wav), "transcribe_job_id": job_id,
                 "n_notes": n_notes, "ace_step_leg": "NOT_RUN"},
        "file_ref": file_ref,
        "tags": ["r7b-loop-a"],
        "source_module": "music_studio",
    })
    try:
        asset = json.loads(body)
    except Exception:
        asset = {}
    asset_id = asset.get("id") or asset.get("asset", {}).get("id")
    step("A5_WORKSPACE_SAVE", st == 201 and bool(asset_id),
         f"status={st} asset_id={asset_id} file_ref={file_ref}")

    st, hdr2, back = http("GET", f"/api/v1/workspace/assets/{asset_id}/file")
    ok = st == 200 and back == wav
    step("A5_WORKSPACE_FILE_ROUNDTRIP", ok,
         f"status={st} bytes={len(back)} byte_identical={back == wav}")

    raise SystemExit(_finish())


if __name__ == "__main__":
    main()
