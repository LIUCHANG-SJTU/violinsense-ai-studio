"""Research A 基线轨道 — 音频级音高检测器对比(YIN / pYIN / torchcrepe)。

科学问题(ViolinSense-Expression 前置): 在揉弦/滑音/走音并存的合成受控信号上,
各检测器对"音高中心"的估计误差是多少? 本文件只建立基线事实, 不宣称真实演奏
泛化性能 — 所有 fixture 都是合成信号, 结果仅代表受控条件。

Audio-level baseline comparison for ViolinSense-Expression (Research A).
Fixtures are synthetic controlled signals; results do NOT claim real-world
playing generalization — that requires the future recorded dataset.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
TORCHCREPE_SRC = Path.home() / "violinsense/external/extracted/torchcrepe-master/torchcrepe-master"
sys.path.insert(0, str(TORCHCREPE_SRC))

SR = 16000  # torchcrepe 原生采样率, 三条检测器统一用它消除重采样变量
OUT = REPO / "runs/pitch_baselines_report.json"


def cents_of(f: float, ref: float = 440.0) -> float:
    return 1200.0 * float(np.log2(f / ref))


# ---------------------------------------------------------------------------
# 受控合成 fixtures(synthetic fixtures with known ground truth)
# ---------------------------------------------------------------------------

def fx_steady() -> tuple[np.ndarray, dict]:
    """纯 A4 长音, 中心 0 cents / Steady A4 tone, center = 0 cents."""
    t = np.arange(SR * 2, dtype=np.float64) / SR
    y = 0.2 * np.sin(2 * np.pi * 440.0 * t)
    return y.astype(np.float32), {"name": "steady_a4", "center_cents": 0.0, "kind": "steady"}


def fx_vibrato() -> tuple[np.ndarray, dict]:
    """A4 + 揉弦: 中心 +18 cents, 5.8 Hz, ±30 cents(真实学生常见区间)。
    Vibrato: center offset +18 cents at 5.8 Hz ±30 cents — the case our
    research claims to solve: naive metrics mistake vibrato for error."""
    t = np.arange(SR * 3, dtype=np.float64) / SR
    inst = 440.0 * 2.0 ** ((18.0 + 30.0 * np.sin(2 * np.pi * 5.8 * t)) / 1200.0)
    y = 0.2 * np.sin(2 * np.pi * np.cumsum(inst) / SR)
    return y.astype(np.float32), {"name": "vibrato_center18", "center_cents": 18.0, "kind": "vibrato"}


def fx_glissando() -> tuple[np.ndarray, dict]:
    """A4→F4 连续滑音(无稳定中心; 检测器应看到单调漂移而非'误差')。
    Continuous glissando A4→F4 — no stable center; monotonic drift expected."""
    t = np.arange(SR * 2, dtype=np.float64) / SR
    inst = np.linspace(440.0, 349.23, t.size)
    y = 0.2 * np.sin(2 * np.pi * np.cumsum(inst) / SR)
    return y.astype(np.float32), {"name": "glissando_a4_f4", "center_cents": None, "kind": "glissando"}


def fx_detuned() -> tuple[np.ndarray, dict]:
    """443 Hz 走音(+11.8 cents) — 必须被识别为偏高而非揉弦。
    Detuned 443 Hz (+11.8 cents) — must read as sharp, not vibrato."""
    t = np.arange(SR * 2, dtype=np.float64) / SR
    y = 0.2 * np.sin(2 * np.pi * 443.0 * t)
    return y.astype(np.float32), {"name": "detuned_443", "center_cents": 1200 * float(np.log2(443 / 440)), "kind": "steady"}


FIXTURES = [fx_steady, fx_vibrato, fx_glissando, fx_detuned]


# ---------------------------------------------------------------------------
# 检测器 / detectors
# ---------------------------------------------------------------------------

def det_numpy_yin(y: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    from engines.acoustic.pitch import extract_pitch

    t0 = time.perf_counter()
    track = extract_pitch(y, SR, engine="numpy_yin")
    return track.f0[track.voiced], track.times[track.voiced], time.perf_counter() - t0


def det_librosa_pyin(y: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    import librosa
    from engines.acoustic.pitch import VIOLIN_FMAX_HZ, VIOLIN_FMIN_HZ

    t0 = time.perf_counter()
    f0, voiced, _ = librosa.pyin(y, fmin=VIOLIN_FMIN_HZ, fmax=VIOLIN_FMAX_HZ, sr=SR)
    idx = np.nonzero(np.asarray(voiced, dtype=bool))[0]
    times = idx * 256 / SR  # librosa 默认 hop=256
    return f0[voiced], times, time.perf_counter() - t0


def det_torchcrepe(y: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    import torch
    import torchcrepe

    audio = torch.from_numpy(y).unsqueeze(0)
    t0 = time.perf_counter()
    # tiny 权重随源码自带; hop=256 保持与另两条检测器同等时间分辨率
    f0, per = torchcrepe.predict(
        audio, SR, hop_length=256, fmin=150.0, fmax=1000.0,
        model="tiny", return_periodicity=True, device="cpu", batch_size=512,
    )
    dt = time.perf_counter() - t0
    f0 = f0.squeeze().numpy()
    per = per.squeeze().numpy()
    mask = (per > 0.5) & (f0 > 0)  # periodicity 充当 voicing
    times = np.arange(f0.size) * 256 / SR
    return f0[mask], times[mask], dt


DETECTORS = {
    "yin_numpy": det_numpy_yin,
    "pyin_librosa": det_librosa_pyin,
    "torchcrepe_tiny": det_torchcrepe,
}


def evaluate(f0: np.ndarray, meta: dict) -> dict:
    """中心估计评估: 全曲中位数 cents(揉弦下中位数≈中心)。
    Median-cents center estimate: for symmetric vibrato the median IS the center."""
    if f0.size == 0:
        return {"voiced_frames": 0, "center_cents": None, "center_abs_err_cents": None}
    cents = np.array([cents_of(float(f)) for f in f0])
    center = float(np.median(cents))
    err = None if meta["center_cents"] is None else round(abs(center - meta["center_cents"]), 2)
    spread = round(float(np.percentile(cents, 95) - np.percentile(cents, 5)), 2)
    return {
        "voiced_frames": int(f0.size),
        "center_cents": round(center, 2),
        "center_abs_err_cents": err,
        "cents_p95_p5_spread": spread,
    }


def main() -> int:
    rows: list[dict] = []
    for fx_fn in FIXTURES:
        y, meta = fx_fn()
        for det_name, det in DETECTORS.items():
            try:
                f0, _times, elapsed = det(y)
                ev = evaluate(f0, meta)
                rows.append({"fixture": meta["name"], "kind": meta["kind"],
                             "detector": det_name, "runtime_sec": round(elapsed, 3),
                             "ground_truth_center_cents": meta["center_cents"], **ev})
                print(f"{meta['name']:18} {det_name:16} center={ev['center_cents']} "
                      f"err={ev['center_abs_err_cents']} spread={ev.get('cents_p95_p5_spread')} "
                      f"({elapsed:.2f}s)", flush=True)
            except Exception as exc:
                rows.append({"fixture": meta["name"], "detector": det_name,
                             "error": f"{type(exc).__name__}: {exc}"[:200]})
                print(f"{meta['name']:18} {det_name:16} ERROR {type(exc).__name__}: {exc}", flush=True)

    # 基线事实的健全性门槛(仅受控合成; 非真实演奏泛化声明)
    # Sanity gates on controlled synthetic signals only.
    gates = []
    for r in rows:
        if "error" in r or r.get("center_abs_err_cents") is None:
            continue
        if r["fixture"] in ("steady_a4", "detuned_443", "vibrato_center18"):
            ok = r["center_abs_err_cents"] <= 15.0
            gates.append({"fixture": r["fixture"], "detector": r["detector"],
                          "center_abs_err_cents": r["center_abs_err_cents"], "pass": ok})

    report = {
        "purpose": "Research A audio-level detector baselines on synthetic fixtures",
        "sample_rate": SR,
        "rows": rows,
        "sanity_gates": gates,
        "gates_all_pass": all(g["pass"] for g in gates) if gates else False,
        "note": "synthetic controlled signals only — no real-playing generalization claim",
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    ok = report["gates_all_pass"] and all("error" not in r for r in rows)
    print(f"PITCH_BASELINES_{'OK' if ok else 'FAILED'} (rows={len(rows)})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
