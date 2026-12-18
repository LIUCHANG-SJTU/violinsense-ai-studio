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

print("WORKER_PROCESS_STARTED", flush=True)  # R6.5: 启动可见性(0字节日志排障)
# R6.5 终极诊断: 每 60s 自动转储全部线程堆栈 — 挂死行必现(诊断后移除)
import faulthandler as _fh
import sys as _sys
_fh.dump_traceback_later(60, repeat=True, file=_sys.stderr)
# R6.6: SIGUSR1 按需转储 — sbatch 看门狗在日志停滞 >120s 时触发,
# 不再依赖固定周期(上次作业 34s 即终, 周期转储来不及触发)
import signal as _signal
try:
    _fh.register(_signal.SIGUSR1, file=_sys.stderr)
except (ValueError, OSError):
    pass  # 非主线程注册场景忽略
import hashlib
import json
print("WSTEP 1: stdlib ok", flush=True)
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

print("WSTEP 2: before job_queue import", flush=True)
from backend.app.database.job_queue import get_job_queue
print("WSTEP 3: job_queue imported", flush=True)  # noqa: E402
print("WSTEP 4: before ace_capability import", flush=True)
from backend.app.services.ace_capability import detect_capability  # noqa: E402

HEARTBEAT_SEC = int(os.environ.get("VSAI_MG_HEARTBEAT_SEC", "30"))
LEASE_SEC = int(os.environ.get("VSAI_MG_LEASE_SEC", "300"))
POLL_IDLE_SEC = int(os.environ.get("VSAI_MG_POLL_IDLE_SEC", "5"))
# R7.0 A6: 常驻服务缓存(按设备键) — 首个任务加载, 后续任务直接复用。
_SERVICES: Dict[str, Any] = {"key": None, "dit": None, "llm": None}

DATA_DIR = Path(os.environ.get("VIOLINSENSE_DATA_DIR", REPO / "data"))
# 产物仅写入受控目录(API 下载端点按同一边界校验)。
# Artifacts go only under this controlled dir (the API download endpoint
# validates against the same boundary).
ATTEMPTS_DIR = DATA_DIR / "musicgen" / "attempts"

# honest fail 消息前缀(单一来源; API 侧提示与测试断言都引用它)。
# Single-sourced honest-fail prefix; referenced by tests and API notices.
HONEST_GPU_NOT_READY_PREFIX = "ACE-Step GPU 未就绪"

print("WSTEP 5: before get_job_queue()", flush=True)
queue = get_job_queue()
print("WSTEP 6: queue constructed", flush=True)
worker_id = f"musicgen-worker-{os.environ.get('SLURM_JOB_ID', 'local')}"


def _fail_honest(job_id: str, reason: str, token: str) -> None:
    """不可重试失败 — GPU 未就绪是状态问题, 不是瞬时故障。

    Non-retryable failure: GPU unavailability is a provisioning state, not a
    transient fault — retrying would churn the queue without new information.
    R6.5 可观测性修正: 失败原因必须落 worker 日志(51547116 实证静默
    闸门失败导致排障盲区)。
    """
    print(f"[musicgen-worker] job {job_id} GATE_FAIL (non-retryable): {reason}",
          flush=True)
    queue.fail(job_id, reason, retryable=False, lease_token=token)


def _run_inference(payload: Dict[str, Any], attempt_dir: Path) -> Path:
    """R6.4 真实接线(原 TODO(GPU-READY) 位置, 唯一调用点)。

    使用 GPU 冒烟验证过的同一调用链(51499198: rtf 0.35-0.43, 10.5GiB,
    4/4 真实 WAV; CPU pilot 51539503: rtf 3.15-5.30 亦可):
      AceStepHandler.initialize_service + LLMHandler.initialize(pt)
      + generate_music(dit, llm, params, config, save_dir)
    环境要求(缺一 → 诚实 RuntimeError, 由 lease 失败处理):
      VIOLINSENSE_ACE_REPO   ACE-Step 1.5 源码目录
      ACE_STEP_MODEL_PATH    已校验权重目录(SHA256 基线在案)
      MUSICGEN_DEVICE        cuda | cpu(默认 cuda)
    输出: attempt_dir/out.wav(经 有限值/非静音 校验后返回)。
    """
    import os as _os
    import shutil as _shutil
    import sys as _sys
    import time as _time

    import soundfile as sf  # noqa: F401 — 输出校验依赖

    ace_repo = _os.environ.get(
        "VIOLINSENSE_ACE_REPO",
        str(Path.home() / "violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"))
    model_root = Path(_os.environ.get(
        "ACE_STEP_MODEL_PATH",
        str(Path.home() / "violinsense/incoming/Ace-Step1.5")))
    if not Path(ace_repo).is_dir():
        raise RuntimeError(f"VIOLINSENSE_ACE_REPO missing: {ace_repo}")
    if not model_root.is_dir():
        raise RuntimeError(f"ACE weights missing: {model_root}")

    device = _os.environ.get("MUSICGEN_DEVICE", "cuda")

    # R7.0 A6: 常驻服务缓存 — Dit/LLM 按设备只加载一次, 多任务复用。
    # 此前每任务重建 AceStepHandler+LLMHandler(CPU 冷载 ~2min 全部重复)。
    # EN: resident service cache — heavy ACE services load once per device
    # and are reused across jobs (previously rebuilt every single task).
    if _SERVICES["key"] != device:
        _sys.path.insert(0, ace_repo)
        from acestep.handler import AceStepHandler
        from acestep.llm_inference import LLMHandler

        _SERVICES.clear()
        t_load = _time.time()
        dit = AceStepHandler()
        info, ok = dit.initialize_service(
            project_root=str(ace_repo),
            config_path=str(model_root / "acestep-v15-turbo"),
            vae_checkpoint=str(model_root / "vae"),
            device=device,
            offload_to_cpu=(device == "cpu"),
        )
        if not ok:
            raise RuntimeError(f"ACE init ok=False: {str(info)[:300]}")
        llm = LLMHandler()
        llm.initialize(checkpoint_dir=str(model_root),
                       lm_model_path="acestep-5Hz-lm-1.7B",
                       backend="pt", device=device)
        _SERVICES.update(key=device, dit=dit, llm=llm)
        print(f"[musicgen] services resident-loaded for device={device} "
              f"in {_time.time()-t_load:.0f}s (reused across jobs)", flush=True)
    dit, llm = _SERVICES["dit"], _SERVICES["llm"]

    from acestep.inference import GenerationConfig, GenerationParams, generate_music

    t0 = _time.time()

    caption = payload["prompt"]
    if payload.get("style"):
        caption = f"{caption}, {payload['style']}"
    lyrics = payload.get("lyrics", "")
    gen_params = GenerationParams(
        caption=caption[:512],
        lyrics=lyrics[:4096],
        instrumental=(not payload.get("with_vocals", bool(lyrics))) and not lyrics,
        duration=int(payload.get("duration_sec", 30)),
        **({"bpm": int(payload["bpm"])} if payload.get("bpm") else {}),
    )
    result = generate_music(
        dit, llm,
        params=gen_params,
        config=GenerationConfig(batch_size=1, audio_format="wav"),
        save_dir=str(attempt_dir / "gen"),
    )
    elapsed = round(_time.time() - t0, 1)
    paths = [a["path"] for a in getattr(result, "audios", [])] \
        if getattr(result, "success", False) else []
    if not paths or not Path(paths[0]).is_file():
        raise RuntimeError(f"generation produced no audio: {str(result)[:300]}")

    import numpy as _np  # 输出验收: 有限值 + 非静音(R6.1 契约)
    data, sr = sf.read(paths[0])
    if not _np.isfinite(data.astype(float)).all():
        raise RuntimeError("generated audio contains non-finite samples")
    rms = float(_np.sqrt((data.astype(float) ** 2).mean()))
    if rms < 1e-4:
        raise RuntimeError(f"generated audio is silent (rms={rms})")

    out_path = attempt_dir / "out.wav"
    _shutil.copy2(paths[0], out_path)
    print(f"[musicgen] generated {len(data)/sr:.1f}s in {elapsed}s "
          f"(rtf={elapsed/(len(data)/sr):.2f}) rms={rms:.3f} device={device}",
          flush=True)
    return out_path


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
    cap = detect_capability(device=os.environ.get("MUSICGEN_DEVICE", "cuda"))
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
    print("WSTEP 7: entering poll loop", flush=True)
    poll_n = 0
    while True:
        poll_n += 1
        print(f"WSTEP 8: poll#{poll_n}", flush=True)
        try:
            job = queue.claim_next(worker_id, job_types=["musicgen"],
                                   lease_seconds=LEASE_SEC)
        except Exception as exc:  # noqa: BLE001 — claim 异常必须可见并存活
            # R6.6: connect_timeout=10 后连接层挂死转异常; 打印真实错误
            # (此前静默阻塞 19s+ 无任何输出), worker 存活继续轮询。
            print(f"WSTEP 9: claim#{poll_n} ERROR {type(exc).__name__}: {exc}",
                  flush=True)
            time.sleep(5)
            continue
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
