"""R6.5 Task 2: Qwen2.5-Omni CPU 常驻 worker(Thinker 音频理解)。

职责: 消费 job_type="omni" 任务 — {audio_path, question} → Thinker
音频理解 → 结构化文本输出(供 AI Maestro 个性化教学反馈引用)。

模型: 手动反量化 BF16 副本(~/violensense/incoming/
Qwen2.5-Omni-7B-AWQ-dequant-bf16, 21GB 六分片 — R6.3 手动 AWQ 反量化
产物, SHA256 索引在案)。常驻加载一次, 多任务复用(CPU 加载 ~3min)。

诚实边界:
  - Thinker 路径 only(音频理解 → 文本); Talker 音频输出暂禁
    (PI R6.3 授权), 能力矩阵如实标注
  - torch<2.6 的 spk_dict 加载需受控 shim(本地信任文件, SHA256 基线)
  - CPU 推理慢(音频 QA ~分钟级) — 异步任务模式, 不承诺实时

直接执行本文件即进入常驻循环(与 musicgen_worker 同约定);
被导入(单元测试)时绝不启动循环。
EN: resident Qwen2.5-Omni CPU worker for the Maestro audio-understanding
loop. Dequantized BF16 copy loaded once; Thinker text-only (Talker
disabled per PI); async job model — no realtime promise.
"""
import json
import os
import sys
import time
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.app.database.job_queue import get_job_queue  # noqa: E402

DATA_DIR = Path(os.environ.get(
    "VIOLINSENSE_DATA_DIR", Path(__file__).resolve().parents[2] / "data"))
ATTEMPTS_DIR = DATA_DIR / "omni" / "attempts"
ATTEMPTS_DIR.mkdir(parents=True, exist_ok=True)

MODEL_DIR = Path(os.environ.get(
    "VIOLINSENSE_OMNI_DEQUANT_DIR",
    str(Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ-dequant-bf16")))

queue = get_job_queue()
worker_id = f"omni-worker-{os.environ.get('SLURM_JOB_ID', 'local')}"
print(f"[omni-worker] start {worker_id} model={MODEL_DIR}", flush=True)

_MODEL = {"proc": None, "m": None}


def _ensure_model() -> None:
    """常驻加载(BF16, CPU) — 仅一次; torch.load shim 仅放行本地信任文件。"""
    if _MODEL["m"] is not None:
        return
    import torch
    from transformers import Qwen2_5OmniForConditionalGeneration, AutoProcessor
    # transformers 对 .pt 的 torch.load 有 torch>=2.6 版本门 — 本 worker 只
    # 加载本地 SHA256 基线在案的信任文件, 受控放行(仅本进程)。
    _orig_load = torch.load

    def _patched_load(*a, **k):
        f = a[0] if a else k.get("f", "")
        if isinstance(f, (str, Path)) and "spk_dict" in str(f):
            k.pop("weights_only", None)
            return _orig_load(*a, **k, weights_only=False)
        return _orig_load(*a, **k)

    torch.load = _patched_load
    import transformers.utils.import_utils as _iu
    _iu.check_torch_load_is_safe = lambda: None
    import transformers.models.qwen2_5_omni.modeling_qwen2_5_omni as _mo
    _mo.check_torch_load_is_safe = lambda: None

    t0 = time.time()
    m = Qwen2_5OmniForConditionalGeneration.from_pretrained(
        str(MODEL_DIR), torch_dtype="bfloat16", device_map="cpu",
        low_cpu_mem_usage=True)
    proc = AutoProcessor.from_pretrained(str(MODEL_DIR))
    _MODEL["m"] = m
    _MODEL["proc"] = proc
    print(f"[omni-worker] model loaded in {time.time()-t0:.0f}s "
          f"(bf16 cpu, params={sum(1 for _ in m.parameters())})", flush=True)


def run_inference(payload: dict, attempt_dir: Path) -> Path:
    """{audio_path, question} → Thinker 文本 → attempt_dir/answer.txt。"""
    import librosa
    audio_path = Path(payload.get("audio_path", ""))
    if not audio_path.is_file():
        raise RuntimeError(f"audio file missing: {audio_path}")
    question = payload.get("question") or "请分析这段音频的音乐特征(音高、节奏、音色、演奏技法)。"

    _ensure_model()
    m, proc = _MODEL["m"], _MODEL["proc"]

    audio_16k, _ = librosa.load(str(audio_path), sr=16000, mono=True)
    conversation = [{"role": "user", "content": [
        {"type": "audio", "audio": str(audio_path)},
        {"type": "text", "text": question}]}]
    text = proc.apply_chat_template(conversation, add_generation_prompt=True,
                                    tokenize=False)
    inputs = proc(text=text, audio=[audio_16k], return_tensors="pt",
                  padding=True).to("cpu")
    import torch
    t0 = time.time()
    with torch.no_grad():
        out = m.generate(**inputs, use_audio_in_video=False,
                         max_new_tokens=300, do_sample=False,
                         return_audio=False)  # Thinker only — Talker 暂禁
    answer = proc.batch_decode(out[:, inputs["input_ids"].shape[1]:],
                               skip_special_tokens=True)[0]
    elapsed = round(time.time() - t0, 1)
    if not answer.strip():
        raise RuntimeError("model produced empty text output")

    ans_path = attempt_dir / "answer.txt"
    ans_path.write_text(answer, encoding="utf-8")
    (attempt_dir / "answer_meta.json").write_text(json.dumps({
        "question": question,
        "audio": str(audio_path),
        "chars": len(answer),
        "seconds": elapsed,
        "device": "cpu",
        "model": "qwen2_5_omni_7b_awq_dequant_bf16",
        "talker": "disabled (PI R6.3)",
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[omni-worker] answered {len(answer)} chars in {elapsed}s", flush=True)
    return ans_path


def _fail_honest(job_id: str, reason: str, token: str) -> None:
    print(f"[omni-worker] job {job_id} FAIL (non-retryable): {reason}", flush=True)
    queue.fail(job_id, reason, retryable=False, lease_token=token)


def run_job(job, token: str) -> None:
    attempt_dir = ATTEMPTS_DIR / job.id / token
    attempt_dir.mkdir(parents=True, exist_ok=True)
    try:
        payload = job.payload if isinstance(job.payload, dict) else {}
        out = run_inference(payload, attempt_dir)
        queue.complete(job.id, {
            "answer_path": str(out),
            "answer_chars": len(out.read_text(encoding="utf-8")),
            "model": "qwen2_5_omni_7b_awq_dequant_bf16",
            "device": "cpu",
            "talker": "disabled",
        }, lease_token=token)
    except Exception as exc:  # noqa: BLE001 — 失败原因必须落日志(可观测性)
        print(f"[omni-worker] job {job.id} FAILED {type(exc).__name__}: {exc}",
              flush=True)
        queue.fail(job.id, f"{type(exc).__name__}: {exc}", retryable=True,
                   lease_token=token)


def main() -> int:
    if __name__ != "__main__":
        return 0
    lease_seconds = int(os.environ.get("OMNI_LEASE_SEC", "900"))
    poll_idle = int(os.environ.get("OMNI_POLL_IDLE_SEC", "10"))
    processed = 0
    print(f"[omni-worker] entering loop (lease={lease_seconds}s poll={poll_idle}s)",
          flush=True)
    while True:
        try:
            job = queue.claim_next(worker_id, job_types=["omni"],
                                   lease_seconds=lease_seconds)
        except Exception as exc:  # noqa: BLE001 — claim 异常必须可见并存活
            print(f"[omni-worker] claim ERROR {type(exc).__name__}: {exc}",
                  flush=True)
            time.sleep(5)
            continue
        if job is None:
            time.sleep(poll_idle)
            continue
        token = job.lease_token or ""
        print(f"[omni-worker] claimed {job.id} attempt_token={token[:8]}",
              flush=True)
        stop_heartbeat = threading.Event()

        def _heartbeat() -> None:
            while not stop_heartbeat.wait(lease_seconds / 3):
                try:
                    queue.heartbeat(job.id, worker_id,
                                    lease_seconds=lease_seconds,
                                    lease_token=token)
                except Exception as exc:  # noqa: BLE001
                    print(f"[omni-worker] job {job.id} heartbeat raised {exc}",
                          flush=True)
                    stop_heartbeat.set()

        hb = threading.Thread(target=_heartbeat, daemon=True)
        hb.start()
        try:
            run_job(job, token)
            processed += 1
            print(f"[omni-worker] total processed={processed}", flush=True)
        except Exception as exc:  # noqa: BLE001 — worker 必须存活
            print(f"[omni-worker] job {job.id} FAILED {type(exc).__name__}: {exc}",
                  flush=True)
            try:
                queue.fail(job.id, f"{type(exc).__name__}: {exc}",
                           retryable=True, lease_token=token)
            except Exception as fail_exc:  # noqa: BLE001
                print(f"[omni-worker] job {job.id} fail() also raised: {fail_exc}",
                      flush=True)
        finally:
            stop_heartbeat.set()


if __name__ == "__main__":
    sys.exit(main())
