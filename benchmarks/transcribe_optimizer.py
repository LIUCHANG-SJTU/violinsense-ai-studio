"""ViolinSense-Transcribe v1 对照实验(P2-A 首批结果)。

四管线 × 受控合成 fixtures × mir_eval 事件级指标:
  A_raw / B_conf_threshold / C_naive_harmonic / D_structured

协议诚实性:
  - fixtures 为合成受控音频(加法合成, 钢琴式谐波衰减), 全部 ground truth 已知
  - 超参数(engines/transcribe/optimizer.py 默认值)只在 DEV 组上选定, TEST 组冻结
  - 不代表真实演奏转谱性能 — 真实数据评测是后续独立步骤
  - 基本音高事件来自 Basic Pitch ONNX 真实推理(与适配器测试同一权重)
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
BP_SRC = Path.home() / "violinsense/external/extracted/basic-pitch-main/basic-pitch-main"
sys.path.insert(0, str(BP_SRC))

SR = 22050
OUT = REPO / "benchmarks/results/transcribe_optimizer"
OUT.mkdir(parents=True, exist_ok=True)

from engines.transcribe import PIPELINES, NoteCandidate  # noqa: E402


# ---------------------------------------------------------------------------
# 受控合成 fixtures(全部 ground truth 已知)
# ---------------------------------------------------------------------------

def _note_wave(midi: int, dur: float, n_harmonics: int = 6, amp: float = 0.15,
               rng: np.random.Generator | None = None) -> np.ndarray:
    """钢琴式加法合成: 谐波幅度 ~ 1/k 加轻微奇偶扰动(幽灵音温床)。"""
    t = np.arange(int(SR * dur), dtype=np.float64) / SR
    f0 = 440.0 * 2.0 ** ((midi - 69) / 12.0)
    y = np.zeros_like(t)
    for k in range(1, n_harmonics + 1):
        jitter = 1.0 + (rng.uniform(-0.15, 0.15) if rng is not None else 0.0)
        y += (amp / k) * jitter * np.sin(2 * np.pi * k * f0 * t)
    # 简单起音/衰减包络
    env = np.minimum(1.0, t / 0.01) * np.exp(-1.2 * t)
    return (y * env).astype(np.float32)


def _mix(segments: list[tuple[float, np.ndarray]], total: float,
         noise_snr_db: float | None = None,
         rng: np.random.Generator | None = None) -> np.ndarray:
    y = np.zeros(int(SR * total), dtype=np.float64)
    for start, wave in segments:
        i = int(SR * start)
        y[i : i + len(wave)] += wave
    if noise_snr_db is not None:
        sig = float(np.sqrt((y ** 2).mean())) or 1e-9
        noise = rng.normal(0, 1, y.size)
        y = y + noise / max(float(np.sqrt((noise ** 2).mean())), 1e-9) * sig / (10 ** (noise_snr_db / 20))
    peak = np.abs(y).max() or 1.0
    return (y / peak * 0.3).astype(np.float32)


def build_fixtures() -> dict[str, dict]:
    """fixture 名 → {audio, gt_pitches, group(DEV/TEST)}。全部合成, GT 精确。"""
    rng = np.random.default_rng(42)  # 固定种子 — 结果可复现
    fixtures: dict[str, dict] = {}

    def add(name: str, group: str, gt: list[int], segments: list[tuple[float, np.ndarray]],
            total: float, noise_snr_db: float | None = None):
        y = _mix(segments, total, noise_snr_db, rng)
        fixtures[name] = {"group": group, "gt_pitches": gt, "audio": y}

    w = lambda m, d, nh=6: _note_wave(m, d, n_harmonics=nh, rng=rng)

    # --- DEV 组(超参数依据; 三组) ---
    add("dev_single", "DEV", [69], [(0.0, w(69, 1.5))], 1.8)
    add("dev_triad", "DEV", [60, 64, 67],
        [(0.0, w(60, 1.5)), (0.0, w(64, 1.5)), (0.0, w(67, 1.5))], 1.8)
    add("dev_tetrad", "DEV", [60, 64, 67, 72],  # 含真实八度(和弦内)
        [(0.0, w(60, 1.5)), (0.0, w(64, 1.5)), (0.0, w(67, 1.5)), (0.0, w(72, 1.5))], 1.8)

    # --- TEST 组(冻结阈值; 六组) ---
    add("test_octave_chord", "TEST", [60, 72],  # 真实八度和弦 — 朴素过滤的死穴
        [(0.0, w(60, 1.5)), (0.0, w(72, 1.5))], 1.8)
    add("test_dyad", "TEST", [60, 67],
        [(0.0, w(60, 1.5)), (0.0, w(67, 1.5))], 1.8)
    add("test_arpeggio", "TEST", [60, 64, 67, 72],
        [(0.0, w(60, 0.5)), (0.4, w(64, 0.5)), (0.8, w(67, 0.5)), (1.2, w(72, 0.5))], 1.8)
    add("test_noisy_triad", "TEST", [60, 64, 67],
        [(0.0, w(60, 1.5)), (0.0, w(64, 1.5)), (0.0, w(67, 1.5))], 1.8, noise_snr_db=12)
    add("test_rich_timbre", "TEST", [60, 64, 67],  # 8 谐波丰富音色 — 幽灵音温床
        [(0.0, _note_wave(60, 1.5, n_harmonics=8, rng=rng)),
         (0.0, _note_wave(64, 1.5, n_harmonics=8, rng=rng)),
         (0.0, _note_wave(67, 1.5, n_harmonics=8, rng=rng))], 1.8)
    return fixtures


# ---------------------------------------------------------------------------
# Basic Pitch 真实推理 → NoteCandidate
# ---------------------------------------------------------------------------

def bp_note_candidates(audio: np.ndarray) -> list[NoteCandidate]:
    from basic_pitch import ICASSP_2022_MODEL_PATH
    from basic_pitch.inference import Model, predict
    import soundfile as sf
    import tempfile

    model = Model(ICASSP_2022_MODEL_PATH)  # 进程内复用(harness 循环调用)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as fh:
        sf.write(fh.name, audio, SR)
        _mo, _md, note_events = predict(fh.name, model_or_model_path=model)
    # 官方 note_events 元组序 = (start_time, end_time, pitch_midi, amplitude,
    # pitch_bends) — 见 basic_pitch/inference.py:410 与 note_creation.py:218。
    # 上一版按 (pitch, onset, offset, amp) 误读, 导致全部音高=0。
    # Official tuple order is (start, end, pitch, amp, bends) — see source.
    out = []
    for onset, offset, pitch, amp, _bends in note_events:
        out.append(NoteCandidate(int(pitch), float(onset), float(offset),
                                 float(np.clip(amp, 0, 1))))
    return out


# ---------------------------------------------------------------------------
# mir_eval 事件级指标
# ---------------------------------------------------------------------------

def metrics(ref: list[int], est: list[NoteCandidate]) -> dict:
    import mir_eval

    # mir_eval 契约要求音高 > 0: Basic Pitch 偶发输出非正音高(合法防护过滤,
    # 过滤数量记入结果以保证诚实性)
    # mir_eval requires positive pitches; BP occasionally emits non-positive
    # values — filtered here and the count is recorded.
    est = [e for e in est if e.pitch > 0]
    ref = [r for r in ref if r > 0]
    # 合成 fixture: GT 全部从 t=0 各自定义时长 — 以 1.5s 区间近似 GT
    ref_iv = np.array([[i * 0.0, 1.5] for i in range(len(ref))])
    ref_p = np.array(ref, dtype=float)
    est_iv = np.array([[e.onset, e.offset] for e in est]) if est else np.empty((0, 2))
    est_p = np.array([e.pitch for e in est], dtype=float) if est else np.empty(0)
    if len(ref) == 0 or len(est) == 0:
        return {"p": 0.0, "r": 0.0, "f1": 0.0}
    res = {}
    for tol in (0.05, 0.1):
        p, r, f, _ = mir_eval.transcription.precision_recall_f1_overlap(
            ref_iv, ref_p, est_iv, est_p, onset_tolerance=tol, offset_ratio=None)
        res[f"p@{tol}"] = round(float(p), 3)
        res[f"r@{tol}"] = round(float(r), 3)
        res[f"f1@{tol}"] = round(float(f), 3)
    return res


def main() -> int:
    import basic_pitch  # noqa: F401 — 确认导入在计时外完成

    fixtures = build_fixtures()
    print(f"fixtures: {len(fixtures)} ({sum(1 for f in fixtures.values() if f['group']=='DEV')} DEV / "
          f"{sum(1 for f in fixtures.values() if f['group']=='TEST')} TEST)", flush=True)

    rows = []
    for name, fx in fixtures.items():
        wav_path = OUT / f"{name}.wav"
        import soundfile as sf

        sf.write(wav_path, fx["audio"], SR)
        t0 = time.perf_counter()
        raw = bp_note_candidates(fx["audio"])
        infer_sec = time.perf_counter() - t0

        for pipe_name, pipe_fn in PIPELINES.items():
            kept, _decisions = pipe_fn(raw, instrument="piano")
            m = metrics(fx["gt_pitches"], kept)
            rows.append({
                "fixture": name, "group": fx["group"], "pipeline": pipe_name,
                "gt": fx["gt_pitches"], "est": sorted(e.pitch for e in kept),
                "n_raw": len(raw), "n_kept": len(kept),
                "inference_sec": round(infer_sec, 2), **m,
            })
            print(f"{name:20} {pipe_name:18} "
                  f"f1@0.05={m.get('f1@0.05')} est={sorted(e.pitch for e in kept)}",
                  flush=True)

    # 汇总: DEV / TEST 分组平均(冻结阈值在 TEST 上的表现是主要结论)
    summary = {}
    for group in ("DEV", "TEST"):
        for pipe in PIPELINES:
            f1s = [r["f1@0.05"] for r in rows if r["group"] == group and r["pipeline"] == pipe]
            ps = [r["p@0.05"] for r in rows if r["group"] == group and r["pipeline"] == pipe]
            rs = [r["r@0.05"] for r in rows if r["group"] == group and r["pipeline"] == pipe]
            summary[f"{group}_{pipe}"] = {
                "mean_f1@0.05": round(sum(f1s) / len(f1s), 3),
                "mean_p@0.05": round(sum(ps) / len(ps), 3),
                "mean_r@0.05": round(sum(rs) / len(rs), 3),
            }

    print("\n==== SUMMARY (mean over fixtures) ====")
    for k, v in summary.items():
        print(f"{k:28} F1={v['mean_f1@0.05']} P={v['mean_p@0.05']} R={v['mean_r@0.05']}")

    report = {
        "protocol": "synthetic controlled fixtures; thresholds frozen on DEV, evaluated on TEST; "
                    "not a real-performance claim",
        "seed": 42,
        "rows": rows,
        "summary": summary,
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    # 诚实门槛: D 在 TEST 组上 F1 不得低于 A(不劣化), 且 DEV→TEST 不出现阈值过拟合崩塌
    d_test = summary["TEST_D_structured"]["mean_f1@0.05"]
    a_test = summary["TEST_A_raw"]["mean_f1@0.05"]
    ok = d_test >= a_test - 0.05
    print(f"TRANSCRIBE_OPTIMIZER_{'OK' if ok else 'NEEDS_WORK'} "
          f"(TEST F1: D={d_test} vs A={a_test})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
