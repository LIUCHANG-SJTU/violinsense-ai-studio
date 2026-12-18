"""R7.0 A6 驱动: 向常驻 musicgen worker 串行提交两个真实生成任务并轮询到终态。

判据由外层 sbatch 汇总(恰 1 次 resident-loaded + 2 次 generated)。
本驱动只做: 入队 ×2 → 逐任务轮询 succeeded → 校验产物 WAV 存在。
EN: enqueue two real generation jobs against one resident worker and poll
each to succeeded; the sbatch wrapper aggregates the reuse judgment.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.app.database.job_queue import get_job_queue  # noqa: E402

POLL_TIMEOUT = 900  # 每任务: 首个含冷载 ~7min, 复用任务 ~3min


def run_one(queue, prompt: str, duration: int) -> None:
    job = queue.enqueue("musicgen", {
        "engine": "ace-step-1.5",
        "request_version": 1,
        "prompt": prompt,
        "lyrics": "",
        "style": "",
        "bpm": None,
        "duration_sec": duration,
        "with_vocals": False,
    })
    t0 = time.time()
    while time.time() - t0 < POLL_TIMEOUT:
        time.sleep(5)
        cur = queue.get(job.id)
        if cur is None:
            continue
        status = cur.status
        if status in ("succeeded", "failed", "dead_letter"):
            if status != "succeeded":
                raise RuntimeError(
                    f"job {job.id} ended {status}: {cur.error_message}")
            audio = Path(str((cur.result or {}).get("audio_path", "")))
            if not audio.is_file():
                raise RuntimeError(f"job {job.id} audio missing: {audio}")
            print(f"[driver] job {job.id} succeeded in "
                  f"{time.time()-t0:.0f}s audio={audio.stat().st_size}B",
                  flush=True)
            return
    raise TimeoutError(f"job {job.id} not terminal in {POLL_TIMEOUT}s")


def main() -> int:
    queue = get_job_queue()
    run_one(queue, "gentle acoustic sketch with soft piano", 10)
    run_one(queue, "warm strings phrase, calm and slow", 10)
    print("[driver] BOTH_JOBS_SUCCEEDED", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
