"""Basic Pitch 转录常驻 Worker(P1-A): PostgreSQL 队列 → 真实推理 → 结果落库。

架构(P0-1.4 语义全部生效):
  - claim_next 领取 transcription 任务 → 获得 lease_token(所有权凭证)
  - 推理期间每 HEARTBEAT_SEC 心跳续租; 心跳失败(被接管)立即放弃本次推理
  - 完成: complete(..., lease_token) — 过期 Worker 的迟到结果会被拒绝
  - 失败: fail(..., retryable=True) → 重试直至 max_attempts → dead_letter
  - 模型只在进程启动时加载一次(ONNX session 复用, 避免每请求重复加载)
  - 环境变量 DATABASE_URL 必须指向 postgres; 驱动缺失时 get_job_queue 显式抛错

Run: PYTHONPATH=. python backend/workers/transcribe_worker.py (via sbatch).
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
BP_SRC = Path.home() / "violinsense/external/extracted/basic-pitch-main/basic-pitch-main"
sys.path.insert(0, str(BP_SRC))

from backend.app.database.job_queue import get_job_queue  # noqa: E402

HEARTBEAT_SEC = 30
LEASE_SEC = 300
POLL_IDLE_SEC = 5
DATA_DIR = Path(os.environ.get("VIOLINSENSE_DATA_DIR", REPO / "data"))
MIDI_DIR = DATA_DIR / "midi"
MIDI_DIR.mkdir(parents=True, exist_ok=True)

queue = get_job_queue()
worker_id = f"bp-worker-{os.environ.get('SLURM_JOB_ID', 'local')}"
print(f"[worker] start {worker_id} queue={type(queue).__name__}", flush=True)

# 模型加载一次(全局复用)/ load the ONNX model once, reuse per request
from basic_pitch import ICASSP_2022_MODEL_PATH  # noqa: E402
from basic_pitch.inference import predict  # noqa: E402

print(f"[worker] model={ICASSP_2022_MODEL_PATH.name} loaded", flush=True)

processed = 0
while True:
    job = queue.claim_next(worker_id, job_types=["transcription"], lease_seconds=LEASE_SEC)
    if job is None:
        time.sleep(POLL_IDLE_SEC)
        continue

    token = job.lease_token or ""
    payload = job.payload
    audio_path = Path(str(payload.get("audio_path", "")))
    print(f"[worker] job {job.id} audio={audio_path.name if audio_path.exists() else 'MISSING'}",
          flush=True)
    try:
        if not audio_path.is_file():
            queue.fail(job.id, f"audio file not found: {audio_path}",
                       retryable=False, lease_token=token)
            continue

        # 推理(每次心跳间隔检查一次所有权; basic-pitch 单段推理通常 < 30s)
        result = predict(str(audio_path))
        if not queue.heartbeat(job.id, worker_id, LEASE_SEC, lease_token=token):
            # 所有权丢失(租约过期被接管) — 放弃本次推理, 不提交
            print(f"[worker] job {job.id} lease lost mid-inference; abandoning", flush=True)
            continue
        _model_out, midi_data, _note_events = result

        midi_path = MIDI_DIR / f"{job.id}.mid"
        midi_data.write(str(midi_path))

        import pretty_midi

        pm = pretty_midi.PrettyMIDI(str(midi_path))
        notes = [
            {"pitch": int(n.pitch), "start": round(float(n.start), 3),
             "end": round(float(n.end), 3), "velocity": int(n.velocity)}
            for inst in pm.instruments for n in inst.notes
        ]

        # MIDI bytes → MusicIR(统一中间表示)
        from musicir.converters.midi import midi_bytes_to_musicir

        doc = midi_bytes_to_musicir(midi_path.read_bytes(), title=f"Transcription {job.id}")
        doc_json = doc.to_json() if hasattr(doc, "to_json") else json.dumps(doc.to_dict())
        doc_path = MIDI_DIR / f"{job.id}.musicir.json"
        doc_path.write_text(doc_json, encoding="utf-8")

        queue.complete(job.id, {
            "midi_path": str(midi_path),
            "musicir_path": str(doc_path),
            "n_notes": len(notes),
            "notes_preview": notes[:64],
            "model": "basic-pitch icassp_2022 (onnx)",
            "engine": "basic_pitch",
        }, lease_token=token)
        processed += 1
        print(f"[worker] job {job.id} DONE notes={len(notes)} total={processed}", flush=True)
    except Exception as exc:  # noqa: BLE001 — worker 必须存活, 失败转入重试/死信
        print(f"[worker] job {job.id} FAILED {type(exc).__name__}: {exc}", flush=True)
        try:
            queue.fail(job.id, f"{type(exc).__name__}: {exc}", retryable=True, lease_token=token)
        except Exception:
            pass
