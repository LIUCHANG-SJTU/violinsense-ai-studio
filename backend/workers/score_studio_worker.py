"""Score Studio 常驻 Worker(R5 Agent X): OMR(Audiveris) + 钢琴转录(Transkun).

与 transcribe_worker.py 同一套租约/心跳/不可变 attempt 生命周期:
  - claim_next(job_types=["omr", "piano_transcription"]) → heartbeat 线程续租
  - 中间产物写 DATA_DIR/score_studio/attempts/{job_id}/{lease_token}/
  - 只有 complete(凭证) 成功的 Worker 才让 DB 引用该 attempt 的最终路径
  - 引擎不可用/识别失败 → fail(带 stderr 摘录), 绝不伪造 MusicIR

OMR:   engines.omr.audiveris_adapter.recognize(image, work_dir) → MusicIR +
       MusicXML(真实识别; capability gate 失败 → 不可重试 fail)。
Transkun: engines.transcribe.transkun_adapter.transcribe_to_midi(mp3, midi)
       → pretty_midi → musicir.converters.midi.midi_bytes_to_musicir。
       WAV 输入经 ffmpeg(vsomr venv bin 优先) 转 MP3 — 上游 CLI 只读 MP3。
置信度: 两个引擎都不输出逐音符置信度 — result.confidence 如实为 None。

直接 `python score_studio_worker.py` 运行常驻循环; 被导入(单元测试)时绝不
启动循环(与 transcribe_worker 同约定)。数据库 DSN 缺失时 get_job_queue 显式
抛错(禁静默降级)。

EN: Resident worker for Score Studio ext job types (OMR + piano
transcription), sharing the lease/heartbeat/immutable-attempt lifecycle with
transcribe_worker.py. Engine unavailability and recognition failures are
honest `fail`s with stderr excerpts; MusicIR is never fabricated. The claim
loop only starts under direct execution (imports in unit tests never loop).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from backend.app.database.job_queue import get_job_queue  # noqa: E402

HEARTBEAT_SEC = int(os.environ.get("VSAI_SS_HEARTBEAT_SEC", "30"))
LEASE_SEC = int(os.environ.get("VSAI_SS_LEASE_SEC", "600"))  # OMR 实测 ~12s, 余量充足
POLL_IDLE_SEC = 5
DATA_DIR = Path(os.environ.get("VIOLINSENSE_DATA_DIR", REPO / "data"))
ATTEMPTS_DIR = DATA_DIR / "score_studio" / "attempts"
ATTEMPTS_DIR.mkdir(parents=True, exist_ok=True)

# Transkun 引擎 venv(ffmpeg 静态二进制所在) / engine venv bin (bundled ffmpeg)
_ENGINE_BIN_CANDIDATES = (
    os.path.expanduser("~/venvs/vsomr/bin"),
)

queue = get_job_queue()
worker_id = f"ss-worker-{os.environ.get('SLURM_JOB_ID', 'local')}"
print(f"[ss-worker] start {worker_id} queue={type(queue).__name__}", flush=True)


def _find_ffmpeg() -> str | None:
    """ffmpeg 定位: PATH 优先, 其后引擎 venv bin(有界候选, 不全盘 find)。"""
    hit = shutil.which("ffmpeg")
    if hit:
        return hit
    for cand in _ENGINE_BIN_CANDIDATES:
        p = Path(cand) / "ffmpeg"
        if p.is_file():
            return str(p)
    return None


def _wav_to_mp3(audio_path: Path, attempt_dir: Path) -> Path:
    """WAV → MP3(上游 Transkun readAudio 只支持 MP3; 转 MP3 是对上游契约的
    显式适配, 不是隐藏行为)。转换失败 → RuntimeError(Worker 记 fail)。

    WAV -> MP3 via ffmpeg: the upstream CLI only reads MP3; conversion is an
    explicit upstream-contract adaptation, surfaced in the job result.
    """
    ffmpeg = _find_ffmpeg()
    if ffmpeg is None:
        raise RuntimeError(
            "ffmpeg not found (PATH / ~/venvs/vsomr/bin) — cannot convert WAV "
            "to MP3 for Transkun (upstream reads MP3 only)")
    out = attempt_dir / "converted.mp3"
    proc = subprocess.run(
        [ffmpeg, "-y", "-i", str(audio_path), "-b:a", "192k", str(out)],
        capture_output=True, text=True, timeout=300, check=False)
    if proc.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError(
            f"ffmpeg WAV->MP3 conversion failed rc={proc.returncode}: "
            f"{(proc.stderr or '')[-600:]}")
    return out


def _write_artifacts(attempt_dir: Path, doc_dict: dict, extra: dict) -> Path:
    """attempt 产物原子落盘: out.musicir.json + 可选 out.musicxml。"""
    attempt_dir.mkdir(parents=True, exist_ok=True)
    doc_path = attempt_dir / "out.musicir.json"
    tmp = doc_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc_dict, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, doc_path)
    if extra.get("musicxml_text"):
        xml_path = attempt_dir / "out.musicxml"
        xml_path.write_text(str(extra["musicxml_text"]), encoding="utf-8")
        extra["musicxml_path"] = str(xml_path)
    return doc_path


def run_omr_job(job, token: str) -> None:
    """Audiveris 真实识别: capability gate → recognize → MusicIR/MusicXML 产物。"""
    from engines.omr.audiveris_adapter import (
        AudiverisEngineError,
        AudiverisUnavailableError,
        probe_capability,
        recognize,
    )

    image_path = Path(str(job.payload.get("image_path", "")))
    if not image_path.is_file():
        queue.fail(job.id, f"image file not found: {image_path}",
                   retryable=False, lease_token=token)
        return
    attempt_dir = ATTEMPTS_DIR / job.id / token
    work_dir = attempt_dir / "work"
    t0 = time.monotonic()
    cap = probe_capability()
    if not cap.available:
        # 诚实 BLOCKED: 缺 jar/java → 不可重试 fail(缺资产重试无意义)
        # Honest BLOCKED: missing assets → non-retryable fail.
        queue.fail(job.id,
                   f"OMR engine unavailable (honest blocked): missing={cap.missing}",
                   retryable=False, lease_token=token)
        return
    try:
        result = recognize(image_path, work_dir)
    except (AudiverisUnavailableError, AudiverisEngineError) as exc:
        stderr = getattr(exc, "stderr_excerpt", "") or str(exc)
        queue.fail(job.id, f"audiveris failed: {exc} | stderr: {stderr[:800]}",
                   retryable=True, lease_token=token)
        return
    doc_dict = result.musicir
    n_notes = sum(
        1 for p in doc_dict.get("parts", []) for e in p.get("events", [])
        if e.get("kind") == "note")
    doc_path = _write_artifacts(attempt_dir, doc_dict, {
        "musicxml_text": result.musicxml_text,
    })
    queue.complete(job.id, {
        "musicir_path": str(doc_path),
        "musicxml_path": str(attempt_dir / "out.musicxml"),
        "n_notes": n_notes,
        "n_parts": len(doc_dict.get("parts", [])),
        "engine": "audiveris",
        "duration_sec": round(time.monotonic() - t0, 3),
        # 诚实标注: Audiveris 不输出逐音符置信度 / Audiveris emits no
        # per-note confidence — result carries None verbatim.
        "confidence": None,
        "confidence_note": "audiveris does not provide per-note confidence",
    }, lease_token=token)


def run_piano_transcription_job(job, token: str) -> None:
    """Transkun 真实推理: (WAV→MP3) → transcribe_to_midi → MusicIR 产物。"""
    from engines.transcribe.transkun_adapter import (
        TranskunEngineError,
        TranskunUnavailableError,
        probe_capability,
        transcribe_to_midi,
    )

    audio_path = Path(str(job.payload.get("audio_path", "")))
    if not audio_path.is_file():
        queue.fail(job.id, f"audio file not found: {audio_path}",
                   retryable=False, lease_token=token)
        return
    cap = probe_capability()
    if not cap.available:
        queue.fail(job.id,
                   f"Transkun engine unavailable (honest blocked): missing={cap.missing}",
                   retryable=False, lease_token=token)
        return
    attempt_dir = ATTEMPTS_DIR / job.id / token
    # 修正(R5 主代理, E2E 51479006 实证): piano 路径漏建 attempt 目录 —
    # OMR 路径有 mkdir 而 piano 没有, ffmpeg 无法打开输出(rc=254)。
    # Fix (R5 main agent, E2E 51479006): the piano path never created its
    # attempt dir (OMR path does), so ffmpeg could not open its output.
    attempt_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    try:
        if audio_path.suffix.lower() == ".mp3":
            mp3_path = audio_path
            converted = False
        else:
            mp3_path = _wav_to_mp3(audio_path, attempt_dir)
            converted = True
        out_midi = attempt_dir / "transkun_out.mid"
        res = transcribe_to_midi(mp3_path, out_midi)
    except (TranskunUnavailableError, TranskunEngineError, RuntimeError) as exc:
        stderr = getattr(exc, "stderr_excerpt", "") or str(exc)
        queue.fail(job.id, f"transkun failed: {exc} | stderr: {stderr[:800]}",
                   retryable=True, lease_token=token)
        return
    midi_bytes = out_midi.read_bytes()
    from musicir.converters.midi import midi_bytes_to_musicir

    doc = midi_bytes_to_musicir(midi_bytes, title=f"Piano transcription {job.id}")
    doc_dict = doc.to_dict()
    n_notes = sum(
        1 for p in doc_dict.get("parts", []) for e in p.get("events", [])
        if e.get("kind") == "note")
    doc_path = _write_artifacts(attempt_dir, doc_dict, {})
    queue.complete(job.id, {
        "musicir_path": str(doc_path),
        "midi_path": str(out_midi),
        "n_notes": n_notes,
        "n_parts": len(doc_dict.get("parts", [])),
        "engine": "transkun",
        "wav_converted_to_mp3": converted,
        "duration_sec": round(res.duration_sec, 3),
        # 诚实标注: Transkun 不输出逐音符置信度
        # Transkun emits no per-note confidence — None verbatim.
        "confidence": None,
        "confidence_note": "transkun does not provide per-note confidence",
    }, lease_token=token)


_RUNNERS = {
    "omr": run_omr_job,
    "piano_transcription": run_piano_transcription_job,
}


def _heartbeat_loop(job, token: str, stop: threading.Event,
                    lease_lost: threading.Event) -> None:
    """独立心跳线程: 心跳被拒/异常 → lease_lost(与 transcribe_worker 同语义)。"""
    while not stop.wait(timeout=HEARTBEAT_SEC):
        try:
            ok = queue.heartbeat(job.id, worker_id, LEASE_SEC, lease_token=token)
        except Exception as exc:  # noqa: BLE001 — 心跳异常视为失租
            print(f"[ss-worker] job {job.id} heartbeat raised {type(exc).__name__}: {exc}",
                  flush=True)
            lease_lost.set()
            return
        if not ok:
            print(f"[ss-worker] job {job.id} heartbeat rejected — lease lost", flush=True)
            lease_lost.set()
            return


def process_job(job, token: str) -> None:
    """单个任务生命周期: 心跳覆盖执行全程; 失租则放弃写盘(产物不晋升)。"""
    runner = _RUNNERS.get(job.job_type)
    if runner is None:
        queue.fail(job.id, f"unknown job_type: {job.job_type}", retryable=False,
                   lease_token=token)
        return
    stop_heartbeat = threading.Event()
    lease_lost = threading.Event()
    hb = threading.Thread(target=_heartbeat_loop,
                          args=(job, token, stop_heartbeat, lease_lost), daemon=True)
    hb.start()
    try:
        if lease_lost.is_set():
            return
        runner(job, token)
    finally:
        stop_heartbeat.set()
        hb.join(timeout=HEARTBEAT_SEC + 5)


def main() -> int:
    """常驻领取循环(仅直跑进入; 导入不启动 — 与 transcribe_worker 同约定)。"""
    processed = 0
    while True:
        job = queue.claim_next(worker_id, job_types=["omr", "piano_transcription"],
                               lease_seconds=LEASE_SEC)
        if job is None:
            time.sleep(POLL_IDLE_SEC)
            continue
        token = job.lease_token or ""
        print(f"[ss-worker] claimed {job.id} type={job.job_type} token={token[:8]}",
              flush=True)
        try:
            process_job(job, token)
            processed += 1
            print(f"[ss-worker] total processed={processed}", flush=True)
        except Exception as exc:  # noqa: BLE001 — worker 必须存活, 失败转入重试/死信
            print(f"[ss-worker] job {job.id} FAILED {type(exc).__name__}: {exc}",
                  flush=True)
            try:
                queue.fail(job.id, f"{type(exc).__name__}: {exc}", retryable=True,
                           lease_token=token)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
