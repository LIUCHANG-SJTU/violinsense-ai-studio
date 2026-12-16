"""VS-Expression benchmark: synthetic controlled grid + real MTG Vibrato Dataset.

EN: Reproducible benchmark for engines/expression/vs_expression.py.
    Layers (labelled honestly, never mixed):
      L1 synthetic controlled signals — exact ground truth (center / vibrato
         rate & extent & duty / portamento / noise sigma / octave content);
      L2 real recordings — MTG Vibrato Dataset (Zenodo 1016050, AGPL-v3),
         vibrato binary label + note name (equal-tempered pitch reference).
         NO per-note segmentation ground truth exists → only detection and
         pitch-consistency metrics are computed, never fabricated.
    Split discipline: DEV and TEST are DISJOINT parameter blocks / sources.
    No threshold was fitted anywhere in this round — all gates are a priori
    design constants of the engine; DEV is used for pipeline sanity only.
    Ablations: (A1) score conditioning off, (A2) asymmetric model off
    (pure-sine baseline), (A3) octave disambiguation off.
ZH: VS-Expression 可复现基准。两层证据如实标注不混用: L1 合成受控信号(真值
    精确); L2 真实录音 — MTG Vibrato Dataset(Zenodo 1016050, AGPL-v3), 提供
    揉弦二分类标签与音名(等程音参考), 无音符分割真值 → 只算检测与音准一致
    性指标, 绝不伪造。划分纪律: DEV/TEST 为不相交参数块/来源; 本轮全部门限
    均为引擎的先验设计常数, 未做任何拟合, DEV 仅用于流水线健全性检查。消融:
    A1 去乐谱条件 / A2 去非对称建模 / A3 去八度消歧。

Usage:
    python benchmarks/vs_expression_benchmark.py [--smoke]
    VIOLINSENSE_VIBRATO_DATA=/path/to/"Vibrato Dataset"  (enables L2)
Output: JSON metrics into _bench_out("vs_expression") (job-private dir).
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from engines.expression.vs_expression import (  # noqa: E402
    CausalExpressionTracker,
    analyze_audio,
)

import argparse  # noqa: E402


def _bench_out(sub: str) -> Path:
    """Benchmark output dir: per-job /tmp path under Slurm; manual runs get an
    isolated mkdtemp dir (PI R5 Task 0 pattern, mirrors align_benchmark.py).
    基准输出目录: 作业内 → /tmp/violinsense_bench/<JOBID>/; 手动运行 → mkdtemp
    独立目录(与 align_benchmark.py 同模式, 防并发互相覆盖)。"""
    env = os.environ.get("VIOLINSENSE_BENCH_OUT")
    if env:
        return Path(env) / sub
    job = os.environ.get("SLURM_JOB_ID")
    if job:
        return Path("/tmp/violinsense_bench") / job / sub
    return Path(tempfile.mkdtemp(prefix="vs_expr_bench_")) / sub


OUT = _bench_out("vs_expression")
OUT.mkdir(parents=True, exist_ok=True)

SR = 8000
REF = 220.0
SMOKE = "--smoke" in sys.argv


# ---------------------------------------------------------------------------
# L1 synthetic generator (same truth-exact construction as the unit tests)
# ---------------------------------------------------------------------------

def synth_note(f0_hz=REF, dur=1.5, sr=SR, amp=0.4, center_cents=0.0,
               vib_amp_cents=0.0, vib_rate=6.0, vib_duty=0.5,
               portamento_cents=0.0, portamento_dur=0.15, noise_cents=0.0,
               harmonics=((1, 1.0),), seed=0, noise_amp=0.0):
    """Deterministic synthetic note; identical construction as the test file.

    ZH: 与单元测试完全一致的确定性合成器(音分域真值, 瞬时频率积分相位)。
    """
    rng = np.random.default_rng(seed)
    n = int(dur * sr)
    t = np.arange(n) / sr
    cents = np.full(n, float(center_cents))
    k_port = int(portamento_dur * sr)
    if portamento_cents != 0.0 and k_port > 0:
        cents[:k_port] += portamento_cents * np.linspace(0.0, 1.0, k_port)
        cents[k_port:] += portamento_cents
    if vib_amp_cents != 0.0:
        cyc = (t * vib_rate) % 1.0
        cents = cents + np.where(
            cyc < vib_duty,
            -vib_amp_cents + 2.0 * vib_amp_cents * cyc / vib_duty,
            vib_amp_cents - 2.0 * vib_amp_cents * (cyc - vib_duty) / (1.0 - vib_duty))
    if noise_cents > 0.0:
        cents = cents + rng.normal(0.0, noise_cents, n)
    freq = f0_hz * 2.0 ** (cents / 1200.0)
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    x = np.zeros(n)
    for hm, ha in harmonics:
        x += amp * ha * np.sin(phase * hm)
    if noise_amp > 0.0:
        x = x + rng.normal(0.0, noise_amp, n)
    fade = min(40, n // 4)
    env = np.ones(n)
    env[:fade] = np.linspace(0.0, 1.0, fade)
    env[-fade:] = np.linspace(1.0, 0.0, fade)
    return x * env


def build_grid(smoke: bool):
    """Parameter grid, split into DISJOINT DEV / TEST blocks.

    EN: DEV = the low-noise block (pipeline sanity only); TEST = all other
        noise levels and every stress case (octave traps, portamento, weak
        signal). No gate is fitted on either block (a priori constants).
    ZH: DEV = 低噪声块(仅健全性); TEST = 其余噪声级与全部压力场景(八度陷阱/
        滑音/弱信号)。门限为先验常数, 不在任何块上拟合。
    """
    cases = []
    centers = [-30.0, 0.0, 25.0]
    rates = [5.0, 6.5]
    extents = [0.0, 25.0, 45.0]
    duties = [0.5, 0.3]
    noises = [2.0, 12.0, 30.0]
    seeds = [0, 1, 2]
    if smoke:
        centers, rates, extents, duties, noises, seeds = [0.0], [6.0], [0.0, 40.0], [0.5], [12.0], [0, 1]
    sid = 0
    for c in centers:
        for r in rates:
            for e in extents:
                for d in duties:
                    for nz in noises:
                        for s in seeds:
                            cases.append({
                                "center_cents": c, "vib_amp_cents": e,
                                "vib_rate": r if e else 6.0,
                                "vib_duty": d if e else 0.5,
                                "noise_cents": nz, "seed": s,
                                "tag": f"c{c}_r{r}_e{e}_d{d}_n{nz}_s{s}",
                            })
                            sid += 1
    # Stress cases (TEST only, never in DEV).
    # 压力场景(仅 TEST)。
    stress = [
        {"center_cents": 0.0, "vib_amp_cents": 40.0, "vib_rate": 6.0,
         "vib_duty": 0.5, "noise_cents": 12.0, "seed": 7,
         "harmonics": ((1, 1.0), (2, 2.5)), "tag": "trap_strong_2nd"},
        {"center_cents": 0.0, "vib_amp_cents": 30.0, "vib_rate": 6.0,
         "vib_duty": 0.5, "noise_cents": 12.0, "seed": 8,
         "harmonics": ((2, 1.0), (3, 0.7), (4, 0.5)), "tag": "trap_missing_f0"},
        {"center_cents": 0.0, "vib_amp_cents": 0.0, "vib_rate": 6.0,
         "vib_duty": 0.5, "noise_cents": 12.0, "seed": 9,
         "portamento_cents": 160.0, "tag": "port_up"},
        {"center_cents": 0.0, "vib_amp_cents": 0.0, "vib_rate": 6.0,
         "vib_duty": 0.5, "noise_cents": 12.0, "seed": 10,
         "portamento_cents": -160.0, "tag": "port_down"},
    ]
    if smoke:
        stress = stress[:1]
    for sc in stress:
        sc.setdefault("harmonics", ((1, 1.0),))
        sc.setdefault("portamento_cents", 0.0)
        cases.append(dict(sc))
    dev = [c for c in cases if c.get("tag") is None and c["noise_cents"] == 2.0]
    test = [c for c in cases if c not in dev]
    return dev, test


def _prf(pred, truth):
    tp = sum(1 for p, t in zip(pred, truth) if p and t)
    fp = sum(1 for p, t in zip(pred, truth) if p and not t)
    fn = sum(1 for p, t in zip(pred, truth) if not p and t)
    prec = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    f1 = (2 * prec * rec / (prec + rec)) if prec and rec else 0.0
    return {"precision": prec, "recall": rec, "f1": f1, "tp": tp, "fp": fp, "fn": fn,
            "n": len(truth)}


def eval_notes(notes, cases, mode_label):
    """Pair engine notes with truth cases in order (1:1 synthesis contract).

    ZH: 合成 1:1 契约下按顺序配对引擎音符与真值。
    """
    center_err, rate_err, extent_err, asym_err = [], [], [], []
    cov_hits = 0
    cov_tot = 0
    vib_pred, vib_truth, port_pred, port_truth = [], [], [], []
    octave_errs = 0
    unmatched = 0
    for note, case in zip(notes, cases):
        if note is None:
            unmatched += 1
            vib_pred.append(False)
            vib_truth.append(case["vib_amp_cents"] > 0)
            port_pred.append(False)
            port_truth.append(case.get("portamento_cents", 0.0) != 0.0)
            continue
        ce = abs(note["pitch_center_cents"] - case["center_cents"])
        center_err.append(ce)
        if ce > 600.0:
            octave_errs += 1
        lo, hi = note["pitch_center_ci95"]
        cov_hits += int(lo <= case["center_cents"] <= hi)
        cov_tot += 1
        t_vib = case["vib_amp_cents"] > 0
        vib_pred.append(bool(note["vibrato_detected"]))
        vib_truth.append(t_vib)
        if t_vib and note["vibrato_detected"]:
            rate_err.append(abs(note["vibrato_rate_hz"] - case["vib_rate"]))
            extent_err.append(abs(note["vibrato_extent_cents"] - 2.0 * case["vib_amp_cents"]))
            curve = note["vibrato_time_curve"]
            if curve and curve["asymmetry_index"] is not None:
                # Engine convention: asym = 2*(s_up - s_dn)/(s_up + s_dn),
                # slopes of the synthetic triangle ∝ 1/duty, 1/(1-duty).
                # 引擎约定: asym = 2*(s_up - s_dn)/(s_up+s_dn), 三角波斜率
                # 与 1/duty、1/(1-duty) 成正比。
                s_up = 1.0 / case["vib_duty"]
                s_dn = 1.0 / (1.0 - case["vib_duty"])
                truth_asym = 2.0 * (s_up - s_dn) / (s_up + s_dn)
                asym_err.append(abs(curve["asymmetry_index"] - truth_asym))
        t_port = case.get("portamento_cents", 0.0) != 0.0
        port_truth.append(t_port)
        port_pred.append(len(note["portamento_events"]) > 0)

    def med(v):
        return float(np.median(v)) if v else None

    def p90(v):
        return float(np.percentile(v, 90)) if v else None

    return {
        "mode_label": mode_label,
        "n_cases": len(cases),
        "n_unmatched_notes": unmatched,
        "center_err_median_cents": med(center_err),
        "center_err_p90_cents": p90(center_err),
        "octave_error_rate": octave_errs / max(1, len(center_err)),
        "vibrato_detection": _prf(vib_pred, vib_truth),
        "rate_err_median_hz": med(rate_err),
        "extent_err_median_cents": med(extent_err),
        "asym_err_median": med(asym_err),
        "portamento_detection": _prf(port_pred, port_truth),
        "ci95_coverage": cov_hits / cov_tot if cov_tot else None,
        "n_coverage": cov_tot,
    }


def run_synthetic():
    dev, test = build_grid(SMOKE)
    t0 = time.perf_counter()
    dev_notes = []
    for c in dev:
        audio = synth_note(seed=c["seed"], center_cents=c["center_cents"],
                           vib_amp_cents=c["vib_amp_cents"], vib_rate=c["vib_rate"],
                           vib_duty=c["vib_duty"], noise_cents=c["noise_cents"],
                           harmonics=c.get("harmonics", ((1, 1.0),)),
                           portamento_cents=c.get("portamento_cents", 0.0))
        res = analyze_audio(audio, SR, REF)
        dev_notes.append(res["notes"][0] if res["notes"] else None)
    dev_res = eval_notes(dev_notes, dev, "DEV(low-noise sanity)")

    test_notes = []
    for c in test:
        audio = synth_note(seed=c["seed"], center_cents=c["center_cents"],
                           vib_amp_cents=c["vib_amp_cents"], vib_rate=c["vib_rate"],
                           vib_duty=c["vib_duty"], noise_cents=c["noise_cents"],
                           harmonics=c.get("harmonics", ((1, 1.0),)),
                           portamento_cents=c.get("portamento_cents", 0.0))
        res = analyze_audio(audio, SR, REF)
        test_notes.append(res["notes"][0] if res["notes"] else None)
    test_res = eval_notes(test_notes, test, "TEST")

    # --- Realtime causal mode on a TEST subset ------------------------------
    rt_cases = test[:24] if not SMOKE else test[:4]
    rt_notes = []
    rt_costs = []
    for c in rt_cases:
        audio = synth_note(seed=c["seed"], center_cents=c["center_cents"],
                           vib_amp_cents=c["vib_amp_cents"], vib_rate=c["vib_rate"],
                           vib_duty=c["vib_duty"], noise_cents=c["noise_cents"],
                           harmonics=c.get("harmonics", ((1, 1.0),)),
                           portamento_cents=c.get("portamento_cents", 0.0))
        audio = np.concatenate((np.zeros(int(0.1 * SR)), audio, np.zeros(int(0.3 * SR))))
        tr = CausalExpressionTracker(REF, SR)
        for i in range(0, audio.size, 997):
            tr.push(audio[i:i + 997])
        tr.flush()
        rt_costs.append(tr.timing_ms_per_frame)
        rt_notes.append(tr.notes[0] if tr.notes else None)
    rt_res = eval_notes(rt_notes, rt_cases, "REALTIME(causal)")
    rt_res["ms_per_frame_median"] = float(np.median(rt_costs)) if rt_costs else None

    # --- Ablations on the TEST block ----------------------------------------
    # 消融 A1: 去乐谱条件 — 在八度陷阱类压力样本上对比条件/无条件中心误差。
    trap_cases = [c for c in test if c.get("tag", "").startswith("trap_")]
    cond_off_err, cond_on_err = [], []
    for c in trap_cases:
        audio = synth_note(seed=c["seed"], center_cents=c["center_cents"],
                           vib_amp_cents=c["vib_amp_cents"], vib_rate=c["vib_rate"],
                           vib_duty=c["vib_duty"], noise_cents=c["noise_cents"],
                           harmonics=c.get("harmonics", ((1, 1.0),)))
        res = analyze_audio(audio, SR, REF, expected_hz=REF)
        n = res["notes"][0] if res["notes"] else None
        if n:
            cond_on_err.append(abs(n["pitch_center_cents"] - c["center_cents"]))
        res_u = analyze_audio(audio, SR, REF)
        n_u = res_u["notes"][0] if res_u["notes"] else None
        if n_u:
            cond_off_err.append(abs(n_u["pitch_center_cents"] - c["center_cents"]))
    abl_conditioning = {
        "n_trap_cases": len(trap_cases),
        "center_err_median_conditioned": float(np.median(cond_on_err)) if cond_on_err else None,
        "center_err_median_unconditioned": float(np.median(cond_off_err)) if cond_off_err else None,
    }

    # Ablation A2: asymmetric model off = "always symmetric" classifier.
    # 消融 A2: 去非对称建模 = "全部判为对称"的纯弦基线分类器。
    asym_cases = [c for c in test if c["vib_amp_cents"] > 0 and c.get("tag") is None]
    truth_asym_label = [c["vib_duty"] != 0.5 for c in asym_cases]
    pred_curve, pred_sine = [], []
    for note, c in zip(test_notes, test):
        if c not in asym_cases:
            continue
        curve = note["vibrato_time_curve"] if note else None
        a = curve["asymmetry_index"] if curve and curve["asymmetry_index"] is not None else None
        pred_curve.append(a is not None and abs(a) > 0.15)
        pred_sine.append(False)  # pure-sine baseline can never see asymmetry
    abl_asym = {
        "n_vibrato_cases": len(asym_cases),
        "asym_detection_with_curve": _prf(pred_curve, truth_asym_label),
        "asym_detection_pure_sine_baseline": _prf(pred_sine, truth_asym_label),
    }

    # Ablation A3: octave disambiguation off on the whole TEST block.
    # 消融 A3: 整个 TEST 块上关闭八度消歧。
    abl_notes = []
    for c in test:
        audio = synth_note(seed=c["seed"], center_cents=c["center_cents"],
                           vib_amp_cents=c["vib_amp_cents"], vib_rate=c["vib_rate"],
                           vib_duty=c["vib_duty"], noise_cents=c["noise_cents"],
                           harmonics=c.get("harmonics", ((1, 1.0),)),
                           portamento_cents=c.get("portamento_cents", 0.0))
        res = analyze_audio(audio, SR, REF, octave_disambiguation=False)
        abl_notes.append(res["notes"][0] if res["notes"] else None)
    abl_octave = eval_notes(abl_notes, test, "TEST(no octave disambiguation)")

    return {
        "dev": dev_res,
        "test": test_res,
        "realtime": rt_res,
        "ablations": {
            "A1_score_conditioning": abl_conditioning,
            "A2_asymmetric_model": abl_asym,
            "A3_octave_disambiguation_off": {
                "center_err_median_cents": abl_octave["center_err_median_cents"],
                "octave_error_rate": abl_octave["octave_error_rate"],
                "vibrato_detection_f1": abl_octave["vibrato_detection"]["f1"],
                "test_reference": {
                    "center_err_median_cents": test_res["center_err_median_cents"],
                    "octave_error_rate": test_res["octave_error_rate"],
                },
            },
        },
        "wall_sec_synthetic": round(time.perf_counter() - t0, 2),
    }


# ---------------------------------------------------------------------------
# L2 real recordings: MTG Vibrato Dataset (AGPL-v3) — detection + pitch
# consistency only (no segmentation truth exists; nothing is fabricated).
# ---------------------------------------------------------------------------

_NOTE_RE = re.compile(r"^([A-G])([#b]?)(-?\d+)$")
_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_name_to_hz(name: str) -> float | None:
    m = _NOTE_RE.match(name.strip())
    if not m:
        return None
    letter, acc, octv = m.group(1), m.group(2), int(m.group(3))
    semi = _SEMITONE[letter] + (1 if acc == "#" else -1 if acc == "b" else 0)
    midi = 12 * (octv + 1) + semi
    return 440.0 * 2.0 ** ((midi - 69) / 12.0)


def _read_wav_mono(path: Path):
    """Read a wav as float mono (scipy → soundfile fallback); None if both fail.

    ZH: 读取 wav 为 float 单声道(scipy → soundfile 回退); 都失败返回 None。
    """
    try:
        from scipy.io import wavfile
        sr, data = wavfile.read(str(path))
        if data.ndim > 1:
            data = data.mean(axis=1)
        data = data.astype(np.float64)
        if np.max(np.abs(data), initial=0.0) > 4.0:
            data = data / 32768.0  # int16-style scaling → [-1, 1]
        return sr, np.asarray(data, dtype=np.float64)
    except Exception:
        pass
    try:
        import soundfile as sf
        data, sr = sf.read(str(path), dtype="float64", always_2d=False)
        if data.ndim > 1:
            data = data.mean(axis=1)
        return sr, data
    except Exception:
        return None


def run_real(data_root: str):
    """Evaluate on the real dataset, grouped DEV=Carlos Vaquero / TEST=MTG-Violin.

    ZH: 真实数据评估, 按来源分组: DEV=Carlos Vaquero 单音, TEST=MTG-Violin
        渲染轨(防来源泄漏; 仅两组, 局限如实披露)。
    """
    root = Path(data_root)
    if not root.exists():
        return {"status": "BLOCKED", "reason": f"dataset path not found: {root}"}

    def load_gt(csv_path: Path):
        rows = []
        with open(csv_path, newline="", encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f):
                fn = (row.get("File_Name") or "").strip()
                note = (row.get("Note") or "").strip()
                lab = (row.get("Presence_of_Vibrato") or "").strip().lower()
                if fn and note:
                    rows.append((fn, note, lab))
        return rows

    groups = {}
    cv_dir = root / "Carlos_Vaquero" / "Violin"
    if cv_dir.exists():
        rows = load_gt(cv_dir / "carlos_violin_GT.csv")
        items = []
        for fn, note, lab in rows:
            hit = list(cv_dir.rglob(fn))
            if hit:
                items.append({"path": hit[0], "note": note, "label": lab})
        groups["dev_carlos_violin"] = items[:24] if SMOKE else items
    mtg_dir = root / "MTG-Violin"
    if mtg_dir.exists():
        rows = load_gt(mtg_dir / "violin_vibrato_GT.csv")
        items = []
        for fn, note, lab in rows:
            hit = list(mtg_dir.rglob(fn))
            if hit:
                items.append({"path": hit[0], "note": note, "label": lab})
        groups["test_mtg_violin"] = items[:8] if SMOKE else items[:40]

    if not groups:
        return {"status": "BLOCKED", "reason": "no violin GT rows matched files"}

    def eval_group(items):
        pred, truth = [], []
        center_errs_cond, center_errs_unc = [], []
        oct_ok_cond, oct_ok_unc, n_pitch = 0, 0, 0
        skipped = 0
        for it in items:
            got = _read_wav_mono(it["path"])
            if got is None:
                skipped += 1
                continue
            sr, x = got
            if x.size < sr // 2 or sr < 8000:
                skipped += 1
                continue
            et_hz = note_name_to_hz(it["note"])
            if et_hz is None:
                skipped += 1
                continue
            cap = int(min(len(x), 6 * sr))
            x = x[:cap]
            res_c = analyze_audio(x, sr, et_hz, expected_hz=et_hz)
            res_u = analyze_audio(x, sr, et_hz)
            n_c = res_c["notes"][0] if res_c["notes"] else None
            n_u = res_u["notes"][0] if res_u["notes"] else None
            lab = 0 if "no vibrato" in it["label"] else (1 if "vibrato" in it["label"] else None)
            det = bool(n_u["vibrato_detected"]) if n_u else False
            if lab is not None:
                pred.append(det)
                truth.append(bool(lab))
            if n_c:
                ce = abs(n_c["pitch_center_cents"])
                center_errs_cond.append(ce)
                oct_ok_cond += int(ce < 50.0)
            if n_u:
                ce = abs(n_u["pitch_center_cents"])
                center_errs_unc.append(ce)
                oct_ok_unc += int(ce < 50.0)
            n_pitch += 1
        return {
            "n_items": len(items),
            "n_skipped": skipped,
            "vibrato_detection_vs_label": _prf(pred, truth),
            "pitch_center_median_abs_err_vs_ET_cents": float(np.median(center_errs_cond)) if center_errs_cond else None,
            "pitch_center_median_abs_err_uncond_cents": float(np.median(center_errs_unc)) if center_errs_unc else None,
            "center_within_50c_rate_conditioned": oct_ok_cond / n_pitch if n_pitch else None,
            "center_within_50c_rate_unconditioned": oct_ok_unc / n_pitch if n_pitch else None,
            "honesty_note": "ET note names are score-like references, not measured "
                            "performance pitch; metrics are consistency checks. "
                            "乐谱名仅为参考, 指标为一致性核对。",
        }

    return {
        "status": "ok",
        "license": "AGPL-v3 (Zenodo 1016050, MTG Vibrato Dataset)",
        "data_root": str(root),
        "split_note": "DEV=Carlos Vaquero single notes / TEST=MTG-Violin renders "
                      "(source-grouped; only 2 groups — limitation disclosed)",
        "groups": {k: eval_group(v) for k, v in groups.items()},
    }


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(REPO), stderr=subprocess.DEVNULL
        ).decode().strip()
    except Exception:
        return "unknown"


def main():
    t0 = time.perf_counter()
    report = {
        "meta": {
            "engine": "expression.vs_expression.v1",
            "git_sha": _git_sha(),
            "slurm_job_id": os.environ.get("SLURM_JOB_ID"),
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "smoke": SMOKE,
            "evidence_labels": {
                "synthetic": "synthetic controlled signals, exact ground truth; "
                             "NOT real-playing validation",
                "real": "MTG Vibrato Dataset (AGPL-v3); detection/consistency only",
            },
            "split_discipline": "DEV/TEST disjoint; no gate fitted (a priori constants)",
        },
    }
    report["synthetic"] = run_synthetic()
    data_root = os.environ.get("VIOLINSENSE_VIBRATO_DATA")
    if data_root:
        report["real"] = run_real(data_root)
    else:
        report["real"] = {"status": "BLOCKED",
                          "reason": "VIOLINSENSE_VIBRATO_DATA not set"}
    report["meta"]["wall_sec_total"] = round(time.perf_counter() - t0, 2)

    out_path = OUT / "report.json"
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)
    print(f"VS_EXPR_BENCH_OK wrote {out_path}")
    print(json.dumps({
        "test_center_err": report["synthetic"]["test"]["center_err_median_cents"],
        "test_vib_f1": report["synthetic"]["test"]["vibrato_detection"]["f1"],
        "test_port_f1": report["synthetic"]["test"]["portamento_detection"]["f1"],
        "coverage": report["synthetic"]["test"]["ci95_coverage"],
        "rt_ms_per_frame": report["synthetic"]["realtime"]["ms_per_frame_median"],
        "real_status": report["real"]["status"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
