"""Transkun vs Basic Pitch 受控对比评测(合成 C4-E4-G4 钢琴琶音)。

[诚实声明 / Honest scope]
  - 全部合成受控信号, ground truth 明确; 只测两条引擎管线的可用性与受控
    信号上的音符级一致性(onset F1 @ ±50ms + 音高集合 Jaccard), 不冒充
    真实演奏转谱性能。
  - Transkun 经真实推理(引擎解释器 = VIOLINSENSE_TRANSKUN_PYTHON, 默认
    ~/venvs/vsomr/bin/python, torch 2.15.0+cpu); 上游 CLI 仅接受 MP3, 合成
    WAV 先经 ffmpeg 转码(不动上游源码)。
  - 本对比 JSON 按任务契约**显式写 benchmarks/results/** 并入库(不走
    benchmark /tmp 冻结机制); runs/ 下仅过程音频/MIDI(不入 Git)。

Controlled comparison of Transkun (real inference, isolated engine venv) vs
Basic Pitch (repo default general transcription engine) on a synthetic
C4-E4-G4 piano arpeggio with known ground truth. Metrics: note-level onset
F1 (±50 ms, exact pitch) and unique-pitch Jaccard. No claim about
real-performance transcription quality.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from engines.transcribe import transkun_adapter  # noqa: E402  (stdlib-only)

BP_SRC = Path.home() / "violinsense/external/extracted/basic-pitch-main/basic-pitch-main"
SR = 44100                       # Transkun 模型 fs(2.0.conf)→ 免重采样路径
ONSET_TOL_SEC = 0.05             # 音符级匹配容差(行业标准 ±50ms)
OUT_RESULTS = REPO / "benchmarks/results/transkun_vs_basicpitch.json"
OUT_RUNS = REPO / "runs/transkun_vs_basicpitch"

# Ground truth: C4-E4-G4 上行琶音(音高, 起始秒, 时长秒)
# 首音符前置 0.3s 静音: t=0 的起音会被上游分段填充吃掉(真实推理实测)。
# A 0.3 s lead-in before the first note: an onset exactly at t=0 gets eaten by
# the upstream segment padding (observed by the first real inference run).
LEAD_IN = 0.3
GT_NOTES = [(60, 0.30, 1.2), (64, 1.55, 1.2), (67, 2.80, 1.2)]


def note_hz(midi: int) -> float:
    return 440.0 * 2.0 ** ((midi - 69) / 12)


def synth_arpeggio() -> np.ndarray:
    """钢琴样合成: 谐波叠加 + 指数衰减包络(受控, 非真实钢琴采样)。"""
    total = int(SR * (GT_NOTES[-1][1] + GT_NOTES[-1][2] + 0.8))
    audio = np.zeros(total, dtype=np.float64)
    for m, start_s, dur in GT_NOTES:
        t = np.arange(int(SR * dur), dtype=np.float64) / SR
        f = note_hz(m)
        env = np.exp(-3.0 * t)
        tone = (np.sin(2 * np.pi * f * t)
                + 0.45 * np.sin(2 * np.pi * 2 * f * t)
                + 0.20 * np.sin(2 * np.pi * 3 * f * t)) * env
        s = int(SR * start_s)
        audio[s:s + len(tone)] += 0.3 * tone
    audio /= np.abs(audio).max()
    return audio.astype(np.float32)


def notes_from_midi(pm) -> list[dict]:
    """pretty_midi → 受控事件表(仅音符, 秒)。pretty_midi → flat note events."""
    return [
        {"pitch": int(n.pitch), "onset": round(float(n.start), 4),
         "offset": round(float(n.end), 4), "velocity": int(n.velocity)}
        for inst in pm.instruments for n in inst.notes
    ]


def match_notes(gt: list[dict], est: list[dict], tol: float = ONSET_TOL_SEC):
    """音符级贪心匹配: 音高相等且 onset 差 ≤ tol。Greedy note-level matching."""
    used = [False] * len(est)
    matched, onset_errs = [], []
    for g in sorted(gt, key=lambda x: x["onset"]):
        best, best_err = None, None
        for i, e in enumerate(est):
            if used[i] or e["pitch"] != g["pitch"]:
                continue
            err = abs(e["onset"] - g["onset"])
            if err <= tol and (best is None or err < best_err):
                best, best_err = i, err
        if best is not None:
            used[best] = True
            matched.append((g["pitch"], est[best]["pitch"]))
            onset_errs.append(best_err)
    return matched, onset_errs


def score(gt: list[dict], est: list[dict]) -> dict:
    matched, errs = match_notes(gt, est)
    n_gt, n_est = len(gt), len(est)
    precision = len(matched) / n_est if n_est else 0.0
    recall = len(matched) / n_gt if n_gt else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if (precision + recall) > 0 else 0.0)
    gt_p, est_p = {n["pitch"] for n in gt}, {n["pitch"] for n in est}
    union = gt_p | est_p
    jacc = len(gt_p & est_p) / len(union) if union else 0.0
    return {
        "n_notes_est": n_est,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1_onset50ms_pitchexact": round(f1, 4),
        "onset_mae_ms": round(1000 * sum(errs) / len(errs), 1) if errs else None,
        "pitch_jaccard_unique": round(jacc, 4),
        "observed_events": est,
    }


def run_transkun(wav_path: Path, out_dir: Path, report: dict) -> dict:
    """Transkun 管线: 能力探测 → WAV→MP3(ffmpeg)→ 上游 CLI → MIDI 解析。"""
    t0 = time.perf_counter()
    cap = transkun_adapter.probe_capability()
    if not cap.available:
        return {"status": "BLOCKED", "status_reason": cap.status_reason,
                "missing": cap.missing}
    ffmpeg = transkun_adapter._find_ffmpeg(cap.python_path)
    if not ffmpeg:
        return {"status": "BLOCKED", "status_reason": "no ffmpeg binary "
                "(PATH or engine venv bin) for WAV->MP3 transcoding"}
    mp3_path = out_dir / "arpeggio.mp3"
    conv = subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav_path),
         "-codec:a", "libmp3lame", "-q:a", "4", str(mp3_path)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    if conv.returncode != 0:
        return {"status": "FAILED", "stage": "wav_to_mp3",
                "stderr_excerpt": conv.stderr[-500:]}
    try:
        result = transkun_adapter.transcribe_to_midi(
            mp3_path, out_dir / "transkun.mid", device="cpu", timeout_sec=1200)
    except transkun_adapter.TranskunUnavailableError as exc:
        return {"status": "BLOCKED", "status_reason": str(exc)[:400]}
    except transkun_adapter.TranskunEngineError as exc:
        return {"status": "FAILED", "stage": "inference",
                "stderr_excerpt": exc.stderr_excerpt[-500:]}
    import pretty_midi
    midi = pretty_midi.PrettyMIDI(result.midi_path)
    return {
        "status": "OK",
        "engine_python": cap.python_path,
        "torch": cap.torch_version,
        "device": result.device,
        "wall_sec_incl_transcode": round(time.perf_counter() - t0, 2),
        "upstream_sec": result.duration_sec,
        "midi_path": result.midi_path,
        **score([{"pitch": m, "onset": s, "offset": s + d} for m, s, d in GT_NOTES],
                notes_from_midi(midi)),
    }


def run_basic_pitch(wav_path: Path, report: dict) -> dict:
    """Basic Pitch 管线(vsai 解释器 + 源码树 ONNX 权重, 与 basic_pitch_adapter
    测试同配方)。Basic Pitch pipeline, same recipe as the adapter test."""
    t0 = time.perf_counter()
    if not BP_SRC.is_dir():
        return {"status": "BLOCKED", "status_reason": f"BP source tree absent: {BP_SRC}"}
    sys.path.insert(0, str(BP_SRC))
    try:
        from basic_pitch import ICASSP_2022_MODEL_PATH
        from basic_pitch.inference import predict
    except Exception as exc:
        return {"status": "BLOCKED",
                "status_reason": f"basic_pitch import failed: {type(exc).__name__}: {exc}"}
    try:
        _model_out, midi_data, _events = predict(str(wav_path))
    except Exception as exc:
        return {"status": "FAILED", "stage": "inference",
                "stderr_excerpt": f"{type(exc).__name__}: {exc}"[:500]}
    return {
        "status": "OK",
        "model": ICASSP_2022_MODEL_PATH.name,
        "wall_sec": round(time.perf_counter() - t0, 2),
        **score([{"pitch": m, "onset": s, "offset": s + d} for m, s, d in GT_NOTES],
                notes_from_midi(midi_data)),
    }


def run() -> int:
    report: dict = {
        "task": "transkun_vs_basicpitch (V1.0 workflow P, real inference)",
        "honest_scope": (
            "Synthetic controlled C4-E4-G4 arpeggio (known ground truth); "
            "measures pipeline readiness + note-level consistency on controlled "
            "signal only, NOT real-performance transcription quality."
        ),
        "onset_tol_sec": ONSET_TOL_SEC,
        "sr": SR,
        "ground_truth": [
            {"pitch": m, "onset": s, "offset": s + d} for m, s, d in GT_NOTES
        ],
        "job_id": os.environ.get("SLURM_JOB_ID"),
    }
    OUT_RUNS.mkdir(parents=True, exist_ok=True)
    OUT_RESULTS.parent.mkdir(parents=True, exist_ok=True)
    wav_path = OUT_RUNS / "arpeggio.wav"
    sf.write(wav_path, synth_arpeggio(), SR)
    report["audio"] = {"wav": str(wav_path),
                       "bytes": wav_path.stat().st_size}

    report["transkun"] = run_transkun(wav_path, OUT_RUNS, report)
    print("transkun:", json.dumps(
        {k: report["transkun"][k] for k in
         ("status", "f1_onset50ms_pitchexact", "n_notes_est", "upstream_sec")
         if k in report["transkun"]}, ensure_ascii=False), flush=True)

    report["basic_pitch"] = run_basic_pitch(wav_path, report)
    print("basic_pitch:", json.dumps(
        {k: report["basic_pitch"][k] for k in
         ("status", "f1_onset50ms_pitchexact", "n_notes_est", "wall_sec")
         if k in report["basic_pitch"]}, ensure_ascii=False), flush=True)

    # 诚实结论字段: 只描述事实, 不做排名性夸大
    tk, bp = report["transkun"], report["basic_pitch"]
    report["verdict"] = {
        "transkun_pipeline": tk.get("status"),
        "basic_pitch_pipeline": bp.get("status"),
        "note": ("Both engines ran real inference on the same controlled audio; "
                 "see per-engine F1/pitch metrics. Transkun runs in the isolated "
                 "vsomr venv and remains an OPTIONAL piano engine; Basic Pitch "
                 "stays the repo default general transcription engine."),
    }
    OUT_RESULTS.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print("WROTE", OUT_RESULTS, flush=True)

    ok = tk.get("status") == "OK" and bp.get("status") == "OK"
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
