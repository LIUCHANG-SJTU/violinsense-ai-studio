"""ViolinSense-Transcribe 对照实验(V1.2 协议修正版)。

P0 修正(评审 §一/§二):
  - 评价经 engines/transcribe/metrics.py: MIDI→Hz(50 cents 容差)+ 双 F1 协议
  - **事件即真值**: 每个 fixture = 事件列表 {pitch, onset, offset, velocity};
    音频由事件合成, 参考标签由同一事件结构生成 — 杜绝琶音 GT 全起音 0 秒类错误
  - **完美预测自检前置**: est=GT 时每个 fixture 必须 F1=1, 不过则在跑
    Basic Pitch 之前直接失败
  - 三层数据集: DEV(旧 8, 已参与设计)/ VALIDATION(3)/ LOCKED TEST(8 新,
    多调性多音区多种子, 从未参与算法设计)
  - 文件卫生: 音频在 TemporaryDirectory 生成并自动销毁; Model() 全程一次;
    只落盘统一结果 JSON(无 WAV/MIDI)

诚实性: 全部合成受控信号; LOCKED TEST 结果是冻结协议下的受控结论,
不代表真实演奏泛化(真实录音评测是后续独立步骤)。
"""
from __future__ import annotations

import json
import sys
import tempfile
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
from engines.transcribe.metrics import dual_protocol_scores  # noqa: E402
from basic_pitch.inference import predict  # noqa: E402


# ---------------------------------------------------------------------------
# 事件结构 → 音频合成(真值与音频同源)
# ---------------------------------------------------------------------------

def _ev(pitch: int, onset: float, offset: float, velocity: float = 0.9) -> dict:
    return {"pitch_midi": pitch, "onset_sec": onset, "offset_sec": offset,
            "velocity": velocity}


def _notes(pitches, onset: float, dur: float, velocity: float = 0.9) -> list[dict]:
    return [_ev(p, onset, onset + dur, velocity) for p in pitches]


def _render_events(events: list[dict], total: float, sr: int = SR,
                   n_harmonics: int = 6, seed: int = 42,
                   noise_snr_db: float | None = None,
                   normalize: bool = True) -> np.ndarray:
    """由事件结构合成音频 — GT 与音频保证同源。"""
    rng = np.random.default_rng(seed)
    y = np.zeros(int(sr * total), dtype=np.float64)
    t_full = np.arange(int(sr * total), dtype=np.float64) / sr
    for ev in events:
        f0 = 440.0 * 2.0 ** ((ev["pitch_midi"] - 69) / 12.0)
        i0, i1 = int(sr * ev["onset_sec"]), int(sr * ev["offset_sec"])
        tt = t_full[i0:i1]
        if tt.size == 0:
            continue
        amp = 0.15 * ev.get("velocity", 0.9)
        wave = np.zeros_like(tt)
        for k in range(1, n_harmonics + 1):
            jitter = 1.0 + rng.uniform(-0.12, 0.12)
            wave += (amp / k) * jitter * np.sin(2 * np.pi * k * f0 * tt)
        env = np.minimum(1.0, (tt - tt[0]) / 0.008) * np.exp(-1.1 * (tt - tt[0]))
        y[i0:i1] += wave * env
    if noise_snr_db is not None:
        sig = float(np.sqrt((y ** 2).mean())) or 1e-9
        noise = rng.normal(0, 1, y.size)
        y = y + noise / max(float(np.sqrt((noise ** 2).mean())), 1e-9) * sig / (10 ** (noise_snr_db / 20))
    if normalize:
        peak = np.abs(y).max() or 1.0
        y = y / peak * 0.3
    return y.astype(np.float32)


def build_datasets() -> dict[str, dict[str, dict]]:
    """三层数据集: 每个条目 = 事件列表(即真值)+ 渲染参数。

    DEV(旧8, 参与过 V1.1 设计)/ VALIDATION(4, 阈值搜索)/
    LOCKED_TEST(10, 全新: 真琶音/力度/快速重复/多调性 — 设计期零接触)。
    """
    datasets: dict[str, dict[str, dict]] = {"DEV": {}, "VALIDATION": {},
                                            "LOCKED_TEST": {}}

    def add(group, name, events, total=1.8, n_harmonics=6, seed=42,
            noise_snr_db=None, normalize=True):
        datasets[group][name] = {
            "events": events, "total": total, "n_harmonics": n_harmonics,
            "seed": seed, "noise_snr_db": noise_snr_db, "normalize": normalize,
        }

    def stagger(pitches, step=0.35, dur=0.32, velocity=0.9):
        """真正连续琶音: 起音逐个错开(评审 §二.2.4 — V1.1 琶音同时起音)。"""
        return [_ev(p, i * step, i * step + dur, velocity)
                for i, p in enumerate(pitches)]

    # --- DEV(旧 8, 参与过 V1.1 设计 — 仅作回归参照) ---
    add("DEV", "dev_single", _notes([69], 0.0, 1.5))
    add("DEV", "dev_triad", _notes([60, 64, 67], 0.0, 1.5))
    add("DEV", "dev_tetrad", _notes([60, 64, 67, 72], 0.0, 1.5))
    add("DEV", "dev_octave_chord", _notes([60, 72], 0.0, 1.5))
    add("DEV", "dev_dyad", _notes([60, 67], 0.0, 1.5))
    add("DEV", "dev_arpeggio", stagger([60, 64, 67, 72]))
    add("DEV", "dev_noisy_triad", _notes([60, 64, 67], 0.0, 1.5), noise_snr_db=12)
    add("DEV", "dev_rich_timbre", _notes([60, 64, 67], 0.0, 1.5), n_harmonics=8)

    # --- VALIDATION(阈值搜索专用) ---
    add("VALIDATION", "val_triad_seed7", _notes([60, 64, 67], 0.0, 1.5), seed=7)
    add("VALIDATION", "val_dense_chord", _notes([60, 62, 64, 67, 69], 0.0, 1.5))
    add("VALIDATION", "val_staccato", _notes([60, 64, 67], 0.0, 0.25))
    add("VALIDATION", "val_octave", _notes([60, 72], 0.0, 1.5))

    # --- LOCKED TEST(10 组全新: 设计期零接触) ---
    add("LOCKED_TEST", "locked2_Dmaj_triad", _notes([62, 66, 69], 0.0, 1.5))
    add("LOCKED_TEST", "locked2_Fmaj_tetrad", _notes([53, 57, 60, 65], 0.0, 1.5))
    add("LOCKED_TEST", "locked2_true_octave_D", _notes([62, 74], 0.0, 1.5))   # D4+D5 真八度
    add("LOCKED_TEST", "locked2_low_fifth", _notes([48, 55], 0.0, 1.5))       # C3+G3 低音区
    add("LOCKED_TEST", "locked2_true_arpeggio",                               # 真连续琶音
        stagger([76, 80, 83, 88], step=0.35, dur=0.32), total=1.8)
    add("LOCKED_TEST", "locked2_noisy_fifth", _notes([55, 62], 0.0, 1.5),
        noise_snr_db=15)
    add("LOCKED_TEST", "locked2_fast_repeats",                                # 快速重复音
        _notes([60], 0.0, 0.3, velocity=0.85)
        + _notes([60], 0.35, 0.65, velocity=0.75)
        + _notes([64], 0.7, 1.0, velocity=0.8), total=1.3)
    add("LOCKED_TEST", "locked2_quiet_dyn",                                   # 力度测试(不归一化)
        _notes([62, 66, 69], 0.0, 1.5, velocity=0.3), n_harmonics=8,
        normalize=False)
    add("LOCKED_TEST", "locked2_seed99_triad", _notes([60, 64, 67], 0.0, 1.5),
        seed=99)
    add("LOCKED_TEST", "locked2_mixed_octave_dyad",                           # 八度+三度混合
        _notes([60, 72], 0.0, 1.5) + _notes([64], 0.0, 1.5), total=1.8)
    return datasets
# ---------------------------------------------------------------------------
# Basic Pitch 推理(模型全程一次; 音频走 TemporaryDirectory 自动销毁)
# ---------------------------------------------------------------------------

_model = None


def _get_model():
    global _model
    if _model is None:
        from basic_pitch import ICASSP_2022_MODEL_PATH
        from basic_pitch.inference import Model

        _model = Model(ICASSP_2022_MODEL_PATH)
    return _model


def bp_note_candidates(audio: np.ndarray, model) -> list[NoteCandidate]:
    """BP 真实推理 → NoteCandidate。note_events 元组序 = (onset, offset, pitch,
    amplitude, bends) — basic_pitch/inference.py:410 官方定义, 上一版误读已修。"""
    import soundfile as sf

    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "in.wav"
        sf.write(wav, audio, SR)
        _mo, _md, note_events = predict(str(wav), model_or_model_path=model)
    out = []
    for onset, offset, pitch, amp, _bends in note_events:
        out.append(NoteCandidate(int(pitch), float(onset), float(offset),
                                 float(np.clip(amp, 0, 1))))
    return out


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main() -> int:
    print("== step 1: perfect-prediction self-check (MUST be F1=1 everywhere) ==",
          flush=True)
    datasets = build_datasets()
    selfcheck_fail = []
    for group, fixtures in datasets.items():
        for name, fx in fixtures.items():
            res = dual_protocol_scores(fx["events"], fx["events"])
            if res["onset_f1"] != 1.0 or res["onset_offset_f1"] != 1.0:
                selfcheck_fail.append((name, res))
    if selfcheck_fail:
        print(f"SELF_CHECK_FAILED: {selfcheck_fail}", flush=True)
        return 2
    print("SELF_CHECK_OK (all fixtures F1=1 with est=GT)", flush=True)

    print("== step 2: render audio + run Basic Pitch once per fixture ==", flush=True)
    model = _get_model()
    bp_results: dict[str, list[NoteCandidate]] = {}
    with tempfile.TemporaryDirectory() as td:
        for group, fixtures in datasets.items():
            for name, fx in fixtures.items():
                audio = _render_events(fx["events"], fx["total"],
                                       n_harmonics=fx["n_harmonics"],
                                       seed=fx["seed"],
                                       noise_snr_db=fx["noise_snr_db"],
                                       normalize=fx.get("normalize", True))
                bp_results[name] = bp_note_candidates(audio, model)
    # TemporaryDirectory 退出即销毁 — 无 WAV 落盘

    print("== step 3: pipelines x three dataset layers ==", flush=True)
    rows = []
    summary: dict[str, dict] = {}
    # B_conf_tuned 阈值经 VALIDATION 搜索选定(评审 §二.2.5 — 禁止硬编码)
    val_rows = []
    for thr in (0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5):
        f1s = []
        for name, fx in datasets["VALIDATION"].items():
            raw = bp_results[name]
            from engines.transcribe import NoteCandidate as _NC
            kept = [e for e in raw if e.confidence >= thr]
            est_events = [{"pitch_midi": e.pitch, "onset_sec": e.onset,
                           "offset_sec": e.offset} for e in kept]
            res = dual_protocol_scores(fx["events"], est_events)
            f1s.append(res["onset_f1"])
        val_rows.append((thr, sum(f1s) / len(f1s)))
    best_thr = max(val_rows, key=lambda x: x[1])[0]
    print(f"VALIDATION threshold search: {val_rows} -> best={best_thr}", flush=True)

    for group, fixtures in datasets.items():
        for name, fx in fixtures.items():
            raw = bp_results[name]
            for pipe_name, pipe_fn in PIPELINES.items():
                params = None
                if pipe_name == "B_conf_tuned":
                    from engines.transcribe import OptimizerParams as _OP
                    params = _OP(threshold=best_thr)
                kept, _decisions = pipe_fn(raw, instrument="piano", params=params)
                est_events = [{"pitch_midi": e.pitch, "onset_sec": e.onset,
                               "offset_sec": e.offset} for e in kept]
                m = dual_protocol_scores(fx["events"], est_events)
                m["n_raw"] = len(raw)
                m["n_kept"] = len(kept)
                rows.append({"layer": group, "fixture": name,
                             "pipeline": pipe_name,
                             "gt_pitches": sorted({e["pitch_midi"]
                                                   for e in fx["events"]}),
                             "est_pitches": sorted({e.pitch for e in kept}),
                             **m})

    for layer in datasets:
        for pipe in PIPELINES:
            rs = [r for r in rows if r["layer"] == layer and r["pipeline"] == pipe]
            if not rs:
                continue
            summary[f"{layer}_{pipe}"] = {
                "mean_onset_f1": round(sum(r["onset_f1"] for r in rs) / len(rs), 3),
                "mean_onset_offset_f1": round(sum(r["onset_offset_f1"] for r in rs) / len(rs), 3),
                "mean_p": round(sum(r["onset_precision"] for r in rs) / len(rs), 3),
                "mean_r": round(sum(r["onset_recall"] for r in rs) / len(rs), 3),
                "total_fp": sum(r["fp"] for r in rs),
                "total_fn": sum(r["fn"] for r in rs),
            }

    print("\n==== SUMMARY ====", flush=True)
    for k, v in summary.items():
        print(f"{k:34} onsetF1={v['mean_onset_f1']} ooF1={v['mean_onset_offset_f1']} "
              f"P={v['mean_p']} R={v['mean_r']} FP={v['total_fp']} FN={v['total_fn']}",
              flush=True)

    report = {
        "protocol": "V1.2: events-as-ground-truth, Hz metrics via metrics.py, "
                    "dual F1 (onset / onset+offset); DEV used in design, "
                    "VALIDATION for tuning, LOCKED_TEST frozen",
        "rows": rows,
        "summary": summary,
        "note": "synthetic controlled signals only — no real-performance claim",
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    # 主要结论门槛: LOCKED_TEST 上 D 的 onset F1 不劣于 A, FP 不多于 A
    d = summary["LOCKED_TEST_D_structured"]
    a = summary["LOCKED_TEST_A_raw"]
    ok = d["mean_onset_f1"] >= a["mean_onset_f1"] - 0.02 and d["total_fp"] <= a["total_fp"]
    print(f"TRANSCRIBE_V12_{'OK' if ok else 'NEEDS_WORK'} "
          f"(LOCKED onsetF1 D={d['mean_onset_f1']} vs A={a['mean_onset_f1']}; "
          f"FP D={d['total_fp']} vs A={a['total_fp']})", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
