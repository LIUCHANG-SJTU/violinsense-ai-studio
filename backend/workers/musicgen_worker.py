"""ACE-Step 1.5 音乐生成常驻 Worker(V1.0 Workflow K)。

结构镜像 backend/workers/transcribe_worker.py(租约/心跳/attempt 产物隔离/
恰好一次 complete), 并带两道诚实闸门:
  1. 能力闸门(运行时): 仅当 detect_capability() == "available" 才真正推理;
     否则任务以不可重试方式 honest fail("ACE-Step GPU 未就绪 (...)" —
     状态可见、原因明确, 不静默滞留队列, 也绝不伪造音频)。
  2. 推理调用点: 见下方 TODO(GPU-READY) 块。ACE-Step pipeline 接线之前
     (scripts/preflight_vsace.py 通过 + Slurm GPU 作业 RUNNING + 权重校验),
     走到该块会抛 RuntimeError → 转为诚实任务失败, 绝不落占位 WAV。

运行方式: python backend/workers/musicgen_worker.py(常驻领取循环);
作为模块导入(单元测试)绝不启动循环 — 与 transcribe_worker 相同的约定。
Run: python backend/workers/musicgen_worker.py (resident claim loop); importing
this module (unit tests) must NOT start the loop — same convention as
transcribe_worker.

Database URL 必须指向 postgres; 驱动缺失时 get_job_queue 显式抛错(禁静默降级)。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from backend.app.database.job_queue import get_job_queue  # noqa: E402
from backend.app.services.ace_capability import detect_capability  # noqa: E402

HEARTBEAT_SEC = int(os.environ.get("VSAI_MG_HEARTBEAT_SEC", "30"))
LEASE_SEC = int(os.environ.get("VSAI_MG_LEASE_SEC", "300"))
POLL_IDLE_SEC = int(os.environ.get("VSAI_MG_POLL_IDLE_SEC", "5"))

DATA_DIR = Path(os.environ.get("VIOLINSENSE_DATA_DIR", REPO / "data"))
# 产物仅写入受控目录(API 下载端点按同一边界校验)。
# Artifacts go only under this controlled dir (the API download endpoint
# validates against the same boundary).
ATTEMPTS_DIR = DATA_DIR / "musicgen" / "attempts"

# honest fail 消息前缀(单一来源; API 侧提示与测试断言都引用它)。
# Single-sourced honest-fail prefix; referenced by tests and API notices.
HONEST_GPU_NOT_READY_PREFIX = "ACE-Step GPU 未就绪"

queue = get_job_queue()
worker_id = f"musicgen-worker-{os.environ.get('SLURM_JOB_ID', 'local')}"


def _fail_honest(job_id: str, reason: str, token: str) -> None:
    """不可重试失败 — GPU 未就绪是状态问题, 不是瞬时故障。

    Non-retryable failure: GPU unavailability is a provisioning state, not a
    transient fault — retrying would churn the queue without new information.
    """
    queue.fail(job_id, reason, retryable=False, lease_token=token)


def _run_inference(payload: Dict[str, Any], attempt_dir: Path) -> Path:
    """TODO(GPU-READY): ACE-Step 1.5 真实推理调用点(唯一接线位置)。

    接线前提(全部满足才允许启用, 缺一不可):
      1. scripts/preflight_vsace.py 全部 PASS(vsace 环境 + 官方 pipeline 导入
         + DiT config/tokenizer 加载);
      2. Slurm A100 作业(vs-ace)处于 RUNNING;
      3. VIOLINSENSE_ACE_STEP_PATH 指向已校验权重(detect_capability==available
         已在 run_job 闸门保证)。

    实现草案(接线时替换 raise; 严禁用程序合成 WAV 冒充生成结果):
      sys.path.insert(0, ACE_REPO)   # ~/violinsense/external/extracted/ACE-Step-1.5-main/...
      from acestep.inference import GenerationConfig, GenerationParams, generate_music
      params = GenerationParams(
          prompt=payload["prompt"] (+ style 组合), lyrics=payload["lyrics"],
          bpm=payload["bpm"], duration_sec=payload["duration_sec"],
          vocal=..., instrumental=...,
      )
      audio_out = generate_music(config=GenerationConfig(...), params=params)
      out_path = attempt_dir / "out.wav"
      torchaudio.save(str(out_path), audio_out.audio, audio_out.sampling_rate)

    TODO(GPU-READY): the ONLY wiring site for real ACE-Step 1.5 inference.
    Preconditions (all mandatory): vsace preflight passes, the Slurm GPU job is
    RUNNING, weights verified (the run_job gate already guarantees the
    capability==available case). Until wired this raises RuntimeError → honest
    job failure. Never fake output with programmatic synthesis.
    """
    raise RuntimeError(
        "ACE-Step inference call site is not wired yet (TODO(GPU-READY) in "
        "backend/workers/musicgen_worker.py); refusing to fabricate audio"
    )


def run_job(job, token: str) -> None:
    """单个 musicgen 任务的完整生命周期。

    顺序: 能力闸门(诚实失败快路径) → 心跳线程 → attempt 产物目录 → 推理
    (TODO 接线点) → 产物回读校验 → 恰好一次 complete。try/finally 保证
    异常路径心跳线程也会停止(优于 transcribe_worker 的线程自终止依赖)。
    Lifecycle: capability gate (honest fast-fail) → heartbeat thread →
    attempt dir → inference (TODO wiring site) → artifact verification →
    exactly-once complete. try/finally stops the heartbeat thread on any
    exception path.
    """
    payload = job.payload

    # --- 1. 能力闸门: GPU 未就绪 → honest fail(不可重试, 消息单一来源) ---
    cap = detect_capability()
    if cap.capability != "available":
        _fail_honest(
            job.id,
            f"{HONEST_GPU_NOT_READY_PREFIX} (capability={cap.capability}; "
            f"missing={','.join(cap.missing) or 'n/a'}; {cap.detail})",
            token,
        )
        return

    # --- 2. 心跳线程: 覆盖推理+写盘+提交全过程(双事件语义, 同转录 Worker) ---
    stop_heartbeat = threading.Event()   # 正常停止(提交完成后)
    lease_lost = threading.Event()       # 真正失租(心跳被拒或心跳异常)

    def heartbeat_loop() -> None:
        while not stop_heartbeat.wait(timeout=HEARTBEAT_SEC):
            try:
                ok = queue.heartbeat(job.id, worker_id, LEASE_SEC, lease_token=token)
            except Exception as exc:
                print(f"[musicgen-worker] job {job.id} heartbeat raised "
                      f"{type(exc).__name__}: {exc}", flush=True)
                lease_lost.set()
                return
            if not ok:
                print(f"[musicgen-worker] job {job.id} heartbeat rejected — lease lost",
                      flush=True)
                lease_lost.set()
                return

    hb = threading.Thread(target=heartbeat_loop, daemon=True)
    hb.start()

    try:
        # --- 3. attempt 产物目录(隔离: 失败/过期 Worker 的产物互不可见) ---
        attempt_dir = ATTEMPTS_DIR / job.id / token
        attempt_dir.mkdir(parents=True, exist_ok=True)

        # 推理前确认所有权: 失租则不做任何工作
        if lease_lost.is_set():
            print(f"[musicgen-worker] job {job.id} lease lost before inference; "
                  "abandoning", flush=True)
            return

        # --- 4. 推理(TODO(GPU-READY) 接线点; 未接线时抛 RuntimeError) ---
        out_path = _run_inference(payload, attempt_dir)

        if lease_lost.is_set():
            print(f"[musicgen-worker] job {job.id} lease lost during inference; "
                  "abandoning (artifacts stay isolated)", flush=True)
            return

        # --- 5. 产物回读校验(真实可解码 + 记录时长/采样率/SHA256) ---
        import soundfile as sf

        info = sf.info(str(out_path))
        duration_sec = info.frames / max(info.samplerate, 1)
        if duration_sec <= 0.0:
            raise RuntimeError("generated audio has zero frames; treating as failure")
        sha_audio = hashlib.sha256(out_path.read_bytes()).hexdigest()
        meta_path = attempt_dir / "metadata.json"
        meta_path.write_text(json.dumps({
            "job_id": job.id,
            "lease_token": token,
            "worker": worker_id,
            "sha256_audio": sha_audio,
            "duration_sec": round(duration_sec, 3),
            "sample_rate": info.samplerate,
            "prompt": payload.get("prompt", ""),
            "style": payload.get("style", ""),
            "bpm": payload.get("bpm"),
            "with_vocals": payload.get("with_vocals"),
            "engine": payload.get("engine", "ace-step-1.5"),
        }, ensure_ascii=False), encoding="utf-8")

        # --- 6. 恰好一次 complete; DB 永久引用该 attempt 的不可变产物 ---
        done = queue.complete(job.id, {
            "audio_path": str(out_path),
            "metadata_path": str(meta_path),
            "sha256_audio": sha_audio,
            "duration_sec": round(duration_sec, 3),
            "sample_rate": int(info.samplerate),
            "engine": payload.get("engine", "ace-step-1.5"),
            "model": "ace-step-1.5",
        }, lease_token=token)
        if done is None:
            print(f"[musicgen-worker] job {job.id} complete rejected (stale token); "
                  f"attempt artifacts remain isolated at {attempt_dir}", flush=True)
            return

        print(f"[musicgen-worker] job {job.id} DONE duration={duration_sec:.2f}s "
              f"sha={sha_audio[:12]} artifacts={attempt_dir}", flush=True)
    finally:
        stop_heartbeat.set()
        hb.join(timeout=HEARTBEAT_SEC + 5)


def main() -> int:
    """常驻领取循环(仅直跑进入; 导入不启动 — 见模块 docstring)。

    异常路径与 transcribe_worker 一致: worker 必须存活, 失败转入重试/死信。
    Resident claim loop (entered only when run as a script). Exception policy
    mirrors transcribe_worker: the worker must survive; failures flow into
    retry/dead-letter handling.
    """
    processed = 0
    while True:
        job = queue.claim_next(worker_id, job_types=["musicgen"],
                               lease_seconds=LEASE_SEC)
        if job is None:
            time.sleep(POLL_IDLE_SEC)
            continue
        token = job.lease_token or ""
        print(f"[musicgen-worker] claimed {job.id} attempt_token={token[:8]}", flush=True)
        try:
            run_job(job, token)
            processed += 1
            print(f"[musicgen-worker] total processed={processed}", flush=True)
        except Exception as exc:  # noqa: BLE001 — worker 必须存活
            print(f"[musicgen-worker] job {job.id} FAILED {type(exc).__name__}: {exc}",
                  flush=True)
            try:
                queue.fail(job.id, f"{type(exc).__name__}: {exc}", retryable=True,
                           lease_token=token)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
