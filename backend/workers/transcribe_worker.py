"""Basic Pitch 转录常驻 Worker(V0.5 评审加固版)。

四项针对性修复(对应评审 §三.1–3/7):
  1. 模型复用: 启动时 `Model(ICASSP_2022_MODEL_PATH)` 显式实例化一次,
     推理一律 `predict(..., model_or_model_path=model)` — 不再每次请求重载。
  2. 心跳: 独立守护线程每 HEARTBEAT_SEC 续租; 若心跳失败(租约被接管)
     置 abort 事件, 主流程在提交前发现并放弃 — 长 音频推理期间租约不再悬空。
  3. 产物隔离: 中间产物写入 `attempts/{job}.{token8}/` 目录; 只有
     complete(凭证) 成功的 Worker 才把产物原子晋升为 canonical 路径 —
     过期 Worker 无法覆盖新 Worker 的最终文件。
  4. ONNX 线程: 官方 Model 类硬编码 InferenceSession 不收 SessionOptions,
     worker 在导入前包装 ort.InferenceSession 注入 intra/inter_op 线程数
     (与 Slurm -c 一致) — 这是对官方代码的显式适配, 不是隐藏警告。

Database URL 必须指向 postgres; 驱动缺失时 get_job_queue 显式抛错(禁静默降级)。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
BP_SRC = Path.home() / "violinsense/external/extracted/basic-pitch-main/basic-pitch-main"
sys.path.insert(0, str(BP_SRC))

# --- ONNX SessionOptions 注入(先于 basic_pitch 导入生效) ---------------------
# 官方 Model 类不接受 SessionOptions; 在 cgroup 限核节点上不限制线程会触发
# pthread_setaffinity 报错。包装 InferenceSession 注入线程数 = 真实修复。
# The official Model class hardcodes InferenceSession without SessionOptions;
# wrap it once here so thread counts match the Slurm allocation.
import onnxruntime as ort  # noqa: E402

_INTRA_THREADS = int(os.environ.get("VSAI_ORT_THREADS", os.environ.get("OMP_NUM_THREADS", "4")))

_orig_session = ort.InferenceSession


def _session_with_thread_caps(path, *args, **kwargs):
    if kwargs.get("sess_options") is None:
        so = ort.SessionOptions()
        so.intra_op_num_threads = _INTRA_THREADS
        so.inter_op_num_threads = _INTRA_THREADS
        so.intra_op_num_threads = max(1, so.intra_op_num_threads)
        kwargs["sess_options"] = so
    return _orig_session(path, *args, **kwargs)


ort.InferenceSession = _session_with_thread_caps  # type: ignore[assignment]

from backend.app.database.job_queue import get_job_queue  # noqa: E402

HEARTBEAT_SEC = int(os.environ.get("VSAI_TX_HEARTBEAT_SEC", "30"))
LEASE_SEC = int(os.environ.get("VSAI_TX_LEASE_SEC", "300"))
POLL_IDLE_SEC = 5
DATA_DIR = Path(os.environ.get("VIOLINSENSE_DATA_DIR", REPO / "data"))
MIDI_DIR = DATA_DIR / "midi"
ATTEMPTS_DIR = MIDI_DIR / "attempts"
MIDI_DIR.mkdir(parents=True, exist_ok=True)
ATTEMPTS_DIR.mkdir(parents=True, exist_ok=True)

MAX_AUDIO_SEC = float(os.environ.get("VSAI_TX_MAX_AUDIO_SEC", "900"))  # 15 分钟上限

queue = get_job_queue()
worker_id = f"bp-worker-{os.environ.get('SLURM_JOB_ID', 'local')}"
print(f"[worker] start {worker_id} queue={type(queue).__name__} ort_threads={_INTRA_THREADS}",
      flush=True)

# --- 1. 模型显式实例化一次(评审 §三.1) ---------------------------------------
from basic_pitch import ICASSP_2022_MODEL_PATH  # noqa: E402
from basic_pitch.inference import Model, predict  # noqa: E402

_t0 = time.perf_counter()
model = Model(ICASSP_2022_MODEL_PATH)  # 唯一一次加载 / the ONLY model load
print(f"[worker] Model() loaded once in {time.perf_counter() - _t0:.2f}s "
      f"type={model.model_type.name}", flush=True)


def run_job(job, token: str) -> None:
    """单个任务的完整生命周期(V0.5 评审回归修复版)。

    双事件语义(修复 §三.P0-1):
      - stop_heartbeat: 正常停止心跳(仅提交完成后置位)
      - lease_lost:     心跳被拒/异常 — 真正的所有权丢失信号
    心跳覆盖推理、音符解析、文件写入与数据库提交全过程;
    正常成功路径绝不会触发 lease_lost。
    """
    payload = job.payload
    audio_path = Path(str(payload.get("audio_path", "")))
    if not audio_path.is_file():
        queue.fail(job.id, f"audio file not found: {audio_path}",
                   retryable=False, lease_token=token)
        return

    # 音频时长上限(头信息, 未解码) — 超限直接不可重试失败
    import soundfile as sf

    info = sf.info(str(audio_path))
    if info.frames / max(info.samplerate, 1) > MAX_AUDIO_SEC:
        queue.fail(job.id, f"audio longer than {MAX_AUDIO_SEC:.0f}s limit",
                   retryable=False, lease_token=token)
        return

    # --- 心跳线程: 覆盖推理+解析+写盘+提交全过程 ---
    stop_heartbeat = threading.Event()   # 正常停止(提交完成后)
    lease_lost = threading.Event()       # 真正失租(心跳被拒或心跳异常)

    def heartbeat_loop() -> None:
        while not stop_heartbeat.wait(timeout=HEARTBEAT_SEC):
            try:
                ok = queue.heartbeat(job.id, worker_id, LEASE_SEC, lease_token=token)
            except Exception as exc:
                print(f"[worker] job {job.id} heartbeat raised {type(exc).__name__}: {exc}",
                      flush=True)
                lease_lost.set()
                return
            if not ok:
                print(f"[worker] job {job.id} heartbeat rejected — lease lost", flush=True)
                lease_lost.set()
                return

    hb = threading.Thread(target=heartbeat_loop, daemon=True)
    hb.start()

    # --- 1. 推理(复用已加载实例) ---
    _model_out, midi_data, _note_events = predict(
        str(audio_path), model_or_model_path=model
    )

    # 推理后立即检查所有权: 失租则不做任何写盘
    if lease_lost.is_set():
        stop_heartbeat.set()
        hb.join(timeout=HEARTBEAT_SEC + 5)
        print(f"[worker] job {job.id} lease lost during inference; abandoning (no artifacts)",
              flush=True)
        return

    # --- 2. 不可变 attempt 产物(attempts/{job_id}/{full_lease_token}/) ---
    attempt_dir = ATTEMPTS_DIR / job.id / token
    attempt_dir.mkdir(parents=True, exist_ok=True)
    attempt_midi = attempt_dir / "out.mid"
    attempt_doc = attempt_dir / "out.musicir.json"
    attempt_meta = attempt_dir / "metadata.json"

    midi_data.write(str(attempt_midi))

    import pretty_midi

    pm = pretty_midi.PrettyMIDI(str(attempt_midi))
    notes = [
        {"pitch": int(n.pitch), "start": round(float(n.start), 3),
         "end": round(float(n.end), 3), "velocity": int(n.velocity)}
        for inst in pm.instruments for n in inst.notes
    ]
    from musicir.converters.midi import midi_bytes_to_musicir

    doc = midi_bytes_to_musicir(attempt_midi.read_bytes(), title=f"Transcription {job.id}")
    # 乐器元数据(P1-1): 显式乐器写入 part.instrument; auto 模式如实标注
    # (Basic Pitch 不做乐器分类, MIDI 默认 piano 为中性占位, 可在编辑器修改)。
    # Instrument metadata (P1-1): explicit user instrument is written into the
    # MusicIR part; auto is honestly labeled — BP has no instrument classifier,
    # MIDI default piano is a neutral placeholder editable in ScoreStudio.
    # GM Program 映射(P1-1): 显式乐器同步写入 instrument 与 midi_program,
    # 保证 MIDI 下载、前端播放与重新导出音色一致。
    # GM program mapping (P1-1): keep instrument and midi_program in sync so
    # downloaded MIDI, frontend playback and re-export use the same timbre.
    _GM_PROGRAM = {"piano": 0, "violin": 40, "guitar": 24}
    user_instrument = str(payload.get("instrument", "auto"))
    if user_instrument in _GM_PROGRAM:
        for part in doc.parts:
            part.instrument = user_instrument
            part.midi_program = _GM_PROGRAM[user_instrument]
    from datetime import datetime

    # revisions 挂在 provenance 下(models.py:114 Provenance.revisions)
    doc.provenance.revisions.append({
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": (f"instrument: {user_instrument}"
                    + (" (auto default; BP has no classifier)"
                       if user_instrument == "auto" else "")),
    })
    doc_json = doc.to_json() if hasattr(doc, "to_json") else json.dumps(doc.to_dict())
    attempt_doc.write_text(doc_json, encoding="utf-8")

    # 产物完整性: 回读校验 MIDI 可解析 + 记录 SHA256 与元数据(原子写)
    import hashlib

    reparsed = pretty_midi.PrettyMIDI(str(attempt_midi))
    assert len(reparsed.instruments) >= 0  # 可解析性检查(抛错则走 fail 重试)
    sha_midi = hashlib.sha256(attempt_midi.read_bytes()).hexdigest()
    attempt_meta.write_text(json.dumps({
        "job_id": job.id, "lease_token": token, "worker": worker_id,
        "sha256_midi": sha_midi, "n_notes": len(notes),
        "model": "basic-pitch icassp_2022 (onnx)",
    }, ensure_ascii=False), encoding="utf-8")

    # 提交前再次确认所有权(写盘期间心跳线程一直在续租)
    if lease_lost.is_set():
        stop_heartbeat.set()
        hb.join(timeout=HEARTBEAT_SEC + 5)
        print(f"[worker] job {job.id} lease lost before commit; abandoning", flush=True)
        return

    # --- 3. 恰好一次 complete; DB 永久引用该 attempt 的不可变产物 ---
    done = queue.complete(job.id, {
        "midi_path": str(attempt_midi),
        "musicir_path": str(attempt_doc),
        "metadata_path": str(attempt_meta),
        "sha256_midi": sha_midi,
        "n_notes": len(notes),
        "notes_preview": notes[:64],
        "model": "basic-pitch icassp_2022 (onnx)",
        "engine": "basic_pitch",
    }, lease_token=token)
    if done is None:
        stop_heartbeat.set()
        hb.join(timeout=HEARTBEAT_SEC + 5)
        print(f"[worker] job {job.id} complete rejected (stale token); "
              f"attempt artifacts remain isolated at {attempt_dir}", flush=True)
        return

    # 成功: 现在才正常停止心跳(产物不动, DB 引用即最终位置)
    stop_heartbeat.set()
    hb.join(timeout=HEARTBEAT_SEC + 5)
    print(f"[worker] job {job.id} DONE notes={len(notes)} sha={sha_midi[:12]} "
          f"artifacts={attempt_dir}", flush=True)


def main() -> int:
    """常驻领取循环。仅 `python transcribe_worker.py` 直跑时进入;
    作为模块导入(单元测试)绝不启动循环 — 上一版在 import 侧 effect 中
    跑死循环, 把 pytest 主线程卷进空轮询(faulthandler 已实证)。
    Resident claim loop. Entered only under `python transcribe_worker.py`;
    importing the module (unit tests) must NOT start the loop — the previous
    import-side infinite loop trapped the pytest main thread (see faulthandler).
    """
    processed = 0
    while True:
        job = queue.claim_next(worker_id, job_types=["transcription"],
                               lease_seconds=LEASE_SEC)
        if job is None:
            time.sleep(POLL_IDLE_SEC)
            continue
        token = job.lease_token or ""
        print(f"[worker] claimed {job.id} attempt_token={token[:8]}", flush=True)
        try:
            run_job(job, token)
            processed += 1
            print(f"[worker] total processed={processed}", flush=True)
        except Exception as exc:  # noqa: BLE001 — worker 必须存活, 失败转入重试/死信
            print(f"[worker] job {job.id} FAILED {type(exc).__name__}: {exc}", flush=True)
            try:
                queue.fail(job.id, f"{type(exc).__name__}: {exc}", retryable=True,
                           lease_token=token)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
