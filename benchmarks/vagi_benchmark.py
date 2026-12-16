"""VAGI 基准评测 — 两阶段协议(DEV 调参冻结 → TEST 单次)。

Workflow VS-Transcribe (V1.0 Round 5). 诚实声明 / Honest scope:

  [证据标签: sbatch 计算节点, 真实推理引擎 + FluidSynth 真实 SF2 渲染]
  - 数据层 A(受控): FluidSynth + GeneralUser-GS.sf2(真实音色库, sha256 锁定)
    从已知 GT 音符列表渲染 22050 Hz 音频 — **合成渲染音频, 非真实录音**;
    GT 完全已知(渲染即真值)。
  - 数据层 B(真实, 尽力而为): MAESTRO v3(GCS 单对象, 真实钢琴演奏录音,
    配套演奏 MIDI 为天然对齐 GT)。计算节点无外网出口时如实标 BLOCKED。
  - 引擎全部真实推理: Basic Pitch(ONNX, vsai)+ Transkun(vsomr 隔离 venv,
    WAV→MP3 转码 — 上游只收 MP3)。不伪造候选、不 mock。
  - 协议: --phase dev 允许调参(BP 阈值网格 / simple-thresh τ / VAGI 权重网格,
    全部只看 DEV); 冻结协议写 frozen_protocol.json 后 --phase test 单次执行,
    不再回调任何超参。TEST 绝不参与调参(诚实纪律)。
  - Transkun 是钢琴 AMT 模型, 对小提琴渲染属 out-of-domain, 结果如实报告
    不做有利性挑选。

用法 / Usage:
    python benchmarks/vagi_benchmark.py --phase dev|test
输出: 作业私有目录(_bench_out 模式)全量 JSON; 小结 JSON+md 归档
benchmarks/results/vagi/(入 Git, 绑定 repo SHA + SLURM JobID)。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from engines.transcribe import transkun_adapter  # noqa: E402
from engines.transcribe.metrics import dual_protocol_scores  # noqa: E402
from engines.transcribe.vagi import CandidateNote, VagiConfig, infer  # noqa: E402
from engines.synthesis import fluidsynth_adapter as fsa  # noqa: E402

SR = 22050
SF2 = Path.home() / "violinsense/assets/soundfonts/GeneralUser-GS.sf2"
BP_SRC = Path.home() / "violinsense/external/extracted/basic-pitch-main/basic-pitch-main"


def _bench_out(sub: str) -> Path:
    """基准输出目录: 作业私有 /tmp 路径; 手动运行 → mkdtemp(防互踩)。"""
    import tempfile

    env = os.environ.get("VIOLINSENSE_BENCH_OUT")
    if env:
        return Path(env) / sub
    job = os.environ.get("SLURM_JOB_ID")
    if job:
        return Path("/tmp/violinsense_bench") / job / sub
    return Path(tempfile.mkdtemp(prefix="vs_vagi_")) / sub


OUT = _bench_out("vagi_benchmark")
RESULTS_DIR = REPO / "benchmarks/results/vagi"


def _smoke_mode() -> bool:
    """冒烟模式判定(惰性求值 — env 开关在下方常量区才解析)。"""
    return int(os.environ.get("VAGI_DEV_CLIPS", 6)) < 6 \
        or bool(os.environ.get("VAGI_SKIP_REAL"))


def _frozen_path() -> Path:
    """正式协议冻结文件位置; 冒烟模式写到作业私有目录(不污染正式协议)。"""
    if _smoke_mode():
        return OUT / "frozen_protocol_smoke.json"
    return RESULTS_DIR / "frozen_protocol.json"

# DEV 网格(仅 DEV 阶段使用; 候选超参显式列出 — 协议可审计)
BP_GRID = [(0.3, 0.2), (0.5, 0.3), (0.7, 0.4)]       # (onset_thr, frame_thr)
SIMPLE_TAU_GRID = [0.4, 0.6, 0.8]                     # 单模型置信度阈值
VAGI_GRID = [dict(tau=t, w_comp=c, fit_target=f)
             for t in (0.35, 0.45, 0.55)
             for c in (0.10, 0.25)
             for f in (0.06, 0.12)]                   # 12 组, DEV 内选优
N_DEV_CLIPS = 6
N_TEST_CLIPS = 6
# Preflight 冒烟开关(环境变量; 默认全量 — 正式协议不受影响):
#   VAGI_DEV_CLIPS=1  → DEV 只渲染 1 条(端到端连通性冒烟)
#   VAGI_SKIP_REAL=1  → 跳过 MAESTRO 真实数据层下载(冒烟省时)
# 正式运行不设这两个变量 — 冻结 seeds 与层级不变。
N_DEV_CLIPS = int(os.environ.get("VAGI_DEV_CLIPS", N_DEV_CLIPS))
SKIP_REAL = bool(os.environ.get("VAGI_SKIP_REAL"))
DEV_SEEDS = list(range(101, 101 + N_DEV_CLIPS))
TEST_SEEDS = list(range(201, 201 + N_TEST_CLIPS))
MAESTRO_REAL_SECONDS = 60     # 真实录音截取窗(限制 Transkun CPU 时间)


# ---------------------------------------------------------------------------
# 数据层 A: FluidSynth 受控渲染(GT 已知)
# ---------------------------------------------------------------------------

def build_clip(seed: int) -> tuple[list, list[dict], float, str]:
    """种子 → (SynthNote 列表, GT 事件表, 时长, 乐器名)。

    内容设计(固定模板 + 种子随机): 4 小节旋律(音阶内), 每小节概率叠加
    八度双音(谐波竞争压力测试)与柱式和弦; 钢琴/小提琴交替(program 0/40)。
    """
    rng = np.random.default_rng(seed)
    program = 0 if seed % 2 == 0 else 40
    instrument = "piano" if program == 0 else "violin"
    spb = 60.0 / float(rng.integers(72, 96))          # 每拍秒数
    lead_in = 0.5
    lo, hi = (48, 84) if program == 0 else (55, 88)
    scale = [0, 2, 4, 5, 7, 9, 11]
    notes: list[fsa.SynthNote] = []
    gt: list[dict] = []

    def add(midi: int, onset: float, dur: float, vel: int) -> None:
        notes.append(fsa.SynthNote(track=0, program=program, midi=int(midi),
                                   onset_sec=round(onset, 4),
                                   dur_sec=round(dur, 4), velocity=int(vel)))
        gt.append({"pitch_midi": int(midi), "onset_sec": round(onset, 4),
                   "offset_sec": round(onset + dur, 4)})

    t = lead_in
    root = int(rng.integers(lo + 7, hi - 16))
    for bar in range(4):
        for _ in range(2):
            root += int(rng.choice([-3, -2, -1, 0, 1, 2, 3]))
            root = int(np.clip(root, lo, hi - 12))
            midi = root + int(rng.choice(scale))
            dur = float(rng.uniform(0.6, 1.1)) * spb
            vel = int(rng.integers(64, 92))
            add(midi, t, dur, vel)
            # 八度双音压力测试: 同时起的高八度(真实演奏常见, 也产生谐波歧义)
            if rng.random() < 0.35 and midi + 12 <= hi:
                add(midi + 12, t, dur * 0.85, vel - 10)
            # 柱式和弦(三度叠置, 多音竞争)
            if rng.random() < 0.3 and midi + 7 <= hi:
                add(midi + 4, t, dur, vel - 12)
            t += dur * float(rng.uniform(1.0, 1.25))
        t += spb  # 小节间留白
    duration = t + 1.0
    return notes, gt, duration, instrument


def render_clip(notes: list, wav_path: Path) -> None:
    """FluidSynth 真实 SF2 渲染(数据层 A; 合成渲染, 非真实录音 — 如实标注)。"""
    if not SF2.is_file():
        raise RuntimeError(f"SF2 asset missing: {SF2}")
    wav_bytes = fsa.render_to_wav(notes, sample_rate=SR, sf2_path=str(SF2))
    wav_path.write_bytes(wav_bytes)


# ---------------------------------------------------------------------------
# 数据层 B: MAESTRO v3 真实录音(尽力而为, 无出口如实 BLOCKED)
# ---------------------------------------------------------------------------

def check_egress() -> dict:
    """有界外网探测(10s 超时): 无出口 → 真实数据层 BLOCKED(如实记录)。"""
    for host, port in (("storage.googleapis.com", 443), ("github.com", 443)):
        try:
            s = socket.create_connection((host, port), timeout=10)
            s.close()
        except OSError as exc:
            return {"egress": "BLOCKED", "host": host,
                    "detail": f"{type(exc).__name__}: {exc}"}
    return {"egress": "OPEN", "host": "storage.googleapis.com"}


def load_maestro_real(clips_needed: int, out_dir: Path) -> list[dict]:
    """下载 MAESTRO v3 单对象(真实钢琴录音+演奏 MIDI), 截取前 60s。

    元数据 = JSON 数组(maestro-v3.0.0.json); 选时长最短的若干条(限制下载
    量与 Transkun CPU 时间)。失败路径全部如实记录并降级为 BLOCKED(不伪造
    真实数据层)。
    """
    import urllib.request

    eg = check_egress()
    if eg["egress"] != "OPEN":
        return []
    meta_url = ("https://storage.googleapis.com/maestro-v3.0.0/"
                "maestro-v3.0.0.json")
    try:
        with urllib.request.urlopen(meta_url, timeout=120) as r:
            rows = json.loads(r.read().decode())
    except Exception as exc:
        print(f"[real-data] metadata fetch failed: {exc}", flush=True)
        return []
    rows = sorted(rows, key=lambda r: float(r["duration"]))
    ffmpeg = transkun_adapter._find_ffmpeg() or "ffmpeg"
    clips: list[dict] = []
    for rec in rows:
        if len(clips) >= clips_needed:
            break
        audio_fn = str(rec["audio_filename"])
        midi_fn = str(rec["midi_filename"])
        if not audio_fn.endswith(".wav"):
            continue
        base = "https://storage.googleapis.com/maestro-v3.0.0/"
        clip_dir = out_dir / "real" / Path(audio_fn).stem
        clip_dir.mkdir(parents=True, exist_ok=True)
        wav_raw = clip_dir / "raw.wav"
        try:
            urllib.request.urlretrieve(base + audio_fn, wav_raw)
        except Exception as exc:
            print(f"[real-data] {audio_fn} download failed: {exc}", flush=True)
            continue
        # 44.1k 立体声 → 22050 单声道 WAV, 截取前 60s(ffmpeg 有界)
        wav_22k = clip_dir / "clip_22050.wav"
        conv = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i",
             str(wav_raw), "-t", str(MAESTRO_REAL_SECONDS), "-ac", "1",
             "-ar", str(SR), str(wav_22k)], capture_output=True, text=True)
        if conv.returncode != 0:
            print(f"[real-data] resample failed: {conv.stderr[-200:]}", flush=True)
            continue
        midi_path = clip_dir / "perf.mid"
        try:
            urllib.request.urlretrieve(base + midi_fn, midi_path)
        except Exception as exc:
            print(f"[real-data] {midi_fn} download failed: {exc}", flush=True)
            continue
        import pretty_midi

        pm = pretty_midi.PrettyMIDI(str(midi_path))
        gt = [{"pitch_midi": int(n.pitch), "onset_sec": round(float(n.start), 4),
               "offset_sec": round(float(n.end), 4)}
              for inst in pm.instruments for n in inst.notes
              if n.end <= MAESTRO_REAL_SECONDS - 0.05]
        if not gt:
            continue
        clips.append({"clip_id": Path(audio_fn).stem, "wav": str(wav_22k),
                      "gt_events": gt, "instrument": "piano_real",
                      "honest_label": ("MAESTRO v3 real piano recording, "
                                       "first 60s; GT = paired performance "
                                       "MIDI (native alignment)")})
        print(f"[real-data] got {audio_fn} ({len(gt)} GT notes)", flush=True)
    return clips


# ---------------------------------------------------------------------------
# 引擎真实推理(带作业内磁盘缓存 — DEV 网格与终评共享同一份引擎输出, 公平
# 且省 Transkun CPU; 缓存只缓存真实推理结果, 不改写任何数值)
# ---------------------------------------------------------------------------

def _cache_load(key: str, out_dir: Path) -> dict | None:
    p = out_dir / "engine_cache" / f"{key}.json"
    if p.is_file():
        return json.loads(p.read_text())
    return None


def _cache_store(key: str, out_dir: Path, payload: dict) -> None:
    d = out_dir / "engine_cache"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{key}.json").write_text(json.dumps(payload, ensure_ascii=False))


def _cands_from_json(raw: list[dict]) -> list[CandidateNote]:
    return [CandidateNote(r["model"], r["pitch_midi"], r["onset_sec"],
                          r["offset_sec"], r.get("confidence", 0.5))
            for r in raw]


def _cands_to_json(cands: list[CandidateNote]) -> list[dict]:
    return [{"model": c.model, "pitch_midi": c.pitch_midi,
             "onset_sec": c.onset_sec, "offset_sec": c.offset_sec,
             "confidence": c.confidence} for c in cands]


def bp_inference_cached(wav_path: Path, onset_thr: float, frame_thr: float,
                        out_dir: Path, clip_id: str
                        ) -> tuple[list[CandidateNote], dict]:
    """BP 真实推理 + 作业内缓存(缓存键含阈值 — 不同阈值不混用)。"""
    key = f"{clip_id}_bp_{onset_thr}_{frame_thr}"
    hit = _cache_load(key, out_dir)
    if hit is not None:
        return _cands_from_json(hit["candidates"]), hit["meta"]
    cands, meta = run_basic_pitch(wav_path, onset_thr, frame_thr)
    _cache_store(key, out_dir, {"candidates": _cands_to_json(cands),
                                "meta": meta})
    return cands, meta


def transkun_inference_cached(wav_path: Path, out_dir: Path, clip_id: str
                              ) -> tuple[list[CandidateNote], dict]:
    """Transkun 真实推理 + 作业内缓存(上游 CPU 慢 — 缓存是必须的)。"""
    key = f"{clip_id}_transkun"
    hit = _cache_load(key, out_dir)
    if hit is not None:
        return _cands_from_json(hit["candidates"]), hit["meta"]
    cands, meta = run_transkun(wav_path, out_dir)
    _cache_store(key, out_dir, {"candidates": _cands_to_json(cands),
                                "meta": meta})
    return cands, meta


def run_basic_pitch(wav_path: Path, onset_thr: float, frame_thr: float
                    ) -> tuple[list[CandidateNote], dict]:
    """Basic Pitch 真实推理 + 逐音符激活置信度(引擎原始输出, 不加工)。"""
    if str(BP_SRC) not in sys.path:
        sys.path.insert(0, str(BP_SRC))
    from basic_pitch import ICASSP_2022_MODEL_PATH
    from basic_pitch.inference import predict

    t0 = time.perf_counter()
    model_out, _midi, note_events = predict(
        str(wav_path), model_or_model_path=ICASSP_2022_MODEL_PATH,
        onset_threshold=onset_thr, frame_threshold=frame_thr)
    wall = time.perf_counter() - t0
    note_mat = model_out["note"]                     # [帧, 88], MIDI 22..107
    frame_times = np.arange(note_mat.shape[0]) * 512.0 / 22050.0
    cands: list[CandidateNote] = []
    for ev in note_events:
        start, end, pitch, _amp = ev[0], ev[1], int(round(ev[2])), ev[3]
        m = (frame_times >= start) & (frame_times <= end)
        col = max(0, min(87, pitch - 22))
        conf = float(np.clip(note_mat[m, col].mean(), 0.0, 1.0)) if m.any() \
            else 0.5
        cands.append(CandidateNote("basic_pitch", pitch, float(start),
                                   float(end), conf))
    meta = {"wall_sec": round(wall, 3), "onset_thr": onset_thr,
            "frame_thr": frame_thr, "n_candidates": len(cands)}
    return cands, meta


def run_transkun(wav_path: Path, out_dir: Path) -> tuple[list[CandidateNote], dict]:
    """Transkun 真实推理(vsomr 隔离 venv; WAV→MP3 — 上游只收 MP3)。

    MIDI 无逐音符置信度 → 中性 0.5(诚实默认, 在 config_used 中声明)。
    """
    cap = transkun_adapter.probe_capability()
    if not cap.available:
        raise RuntimeError(f"transkun BLOCKED: {cap.status_reason}")
    ffmpeg = transkun_adapter._find_ffmpeg(cap.python_path)
    mp3 = out_dir / (wav_path.stem + "_tk.mp3")
    conv = subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i",
         str(wav_path), "-codec:a", "libmp3lame", "-q:a", "4", str(mp3)],
        capture_output=True, text=True, timeout=180)
    if conv.returncode != 0:
        raise RuntimeError(f"wav->mp3 failed: {conv.stderr[-200:]}")
    t0 = time.perf_counter()
    result = transkun_adapter.transcribe_to_midi(
        mp3, out_dir / (wav_path.stem + "_tk.mid"), device="cpu",
        timeout_sec=3600)
    wall = time.perf_counter() - t0
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(result.midi_path)
    cands = [CandidateNote("transkun", int(n.pitch), float(n.start),
                           float(n.end), 0.5)
             for inst in pm.instruments for n in inst.notes]
    meta = {"wall_sec": round(wall, 3), "engine_sec": result.duration_sec,
            "n_candidates": len(cands)}
    return cands, meta


# ---------------------------------------------------------------------------
# 系统包装: 候选集 → 评测事件表
# ---------------------------------------------------------------------------

def est_from_candidates(cands: list[CandidateNote]) -> list[dict]:
    return [{"pitch_midi": c.pitch_midi, "onset_sec": round(c.onset_sec, 4),
             "offset_sec": round(c.offset_sec, 4)} for c in cands]


def eval_system(gt: list[dict], est: list[dict]) -> dict:
    """统一协议: onset F1(±50ms) + onset-offset F1 + P/R + FP/FN。"""
    if not est:
        return {"onset_f1": 0.0, "onset_offset_f1": 0.0, "onset_precision": 0.0,
                "onset_recall": 0.0, "tp": 0, "fp": 0, "fn": len(gt),
                "n_ref": len(gt), "n_est": 0}
    return dual_protocol_scores(gt, est)


def vagi_estimates(audio: np.ndarray, cands: list[CandidateNote],
                   cfg: VagiConfig) -> tuple[list[dict], dict]:
    res = infer(audio, SR, cands, cfg)
    details = [{"pitch_midi": d.pitch_midi, "kept": d.kept,
                "score": round(d.score, 4), "confidence": round(d.confidence, 4),
                "fit_share": round(d.evidence["fit_energy_share"], 4),
                "votes": d.evidence["model_votes"],
                "reason": d.reason} for d in res.decisions]
    return res.notes, {"vagi_rtf": round(res.rtf(), 4),
                       "n_nodes": res.n_nodes,
                       "n_kept": len(res.kept), "details": details}


def load_audio(wav_path: Path) -> np.ndarray:
    import soundfile as sf

    x, sr = sf.read(str(wav_path), dtype="float64", always_2d=False)
    if x.ndim > 1:
        x = x.mean(axis=1)
    assert sr == SR, f"unified protocol SR={SR}, got {sr}"
    return x


# ---------------------------------------------------------------------------
# 阶段执行
# ---------------------------------------------------------------------------

def prepare_clips(seeds: list[int], out_dir: Path, role: str) -> list[dict]:
    """渲染受控 clips(数据层 A)+ 真实数据层(B, 按确定性规则分相)。

    真实 clips 选择规则冻结: MAESTRO 时长升序前 4 条, 前 2 条 = DEV,
    后 2 条 = TEST — DEV/TEST 无重叠(防泄漏), 规则先于任何指标计算。
    """
    clips: list[dict] = []
    for seed in seeds:
        notes, gt, duration, instrument = build_clip(seed)
        wav = out_dir / f"clip_{seed}.wav"
        render_clip(notes, wav)
        clips.append({"clip_id": f"synth_{seed}", "seed": seed,
                      "wav": str(wav), "gt_events": gt,
                      "duration": duration, "instrument": instrument,
                      "honest_label": "FluidSynth-rendered (real SF2), "
                                      "synthetic audio, NOT real recording"})
    real = [] if SKIP_REAL else load_maestro_real(4, out_dir)
    for i, rc in enumerate(real):
        if ("dev" if i < 2 else "test") == role:
            clips.append({"clip_id": f"maestro_{rc['clip_id']}",
                          "wav": rc["wav"], "gt_events": rc["gt_events"],
                          "duration": MAESTRO_REAL_SECONDS,
                          "instrument": rc["instrument"],
                          "honest_label": rc["honest_label"]})
    return clips


def evaluate_clip(clip: dict, systems_cfg: dict, out_dir: Path) -> dict:
    """单 clip 全系统评测(引擎推理经缓存共享 — 各系统同一候选, 公平对照)。"""
    wav = Path(clip["wav"])
    audio = load_audio(wav)
    gt = clip["gt_events"]
    row: dict = {"clip_id": clip["clip_id"], "instrument": clip["instrument"],
                 "duration": round(clip.get("duration",
                                            MAESTRO_REAL_SECONDS), 2),
                 "n_gt": len(gt), "label": clip["honest_label"]}

    # 引擎真实推理(每 clip 一次, 缓存复用)
    bp_cands, bp_meta = bp_inference_cached(wav, 0.5, 0.3, out_dir,
                                            clip["clip_id"])
    row["_bp_meta"] = bp_meta
    try:
        tk_cands, tk_meta = transkun_inference_cached(wav, out_dir,
                                                      clip["clip_id"])
    except RuntimeError as exc:
        row["_transkun_status"] = f"BLOCKED/FAILED: {exc}"[:300]
        tk_cands = []
    else:
        row["_tk_meta"] = tk_meta

    both = bp_cands + tk_cands
    # --- 基线系统 ---
    row["bp_default"] = eval_system(gt, est_from_candidates(bp_cands))
    row["transkun"] = eval_system(gt, est_from_candidates(tk_cands))
    tuned = systems_cfg.get("bp_tuned", {"onset_thr": 0.5, "frame_thr": 0.3})
    if (tuned["onset_thr"], tuned["frame_thr"]) != (0.5, 0.3):
        bp_t_cands, _ = bp_inference_cached(wav, tuned["onset_thr"],
                                            tuned["frame_thr"], out_dir,
                                            clip["clip_id"])
    else:
        bp_t_cands = bp_cands
    row["bp_tuned"] = eval_system(gt, est_from_candidates(bp_t_cands))
    tau = systems_cfg.get("simple_tau", 0.6)
    row["simple_thresh"] = eval_system(
        gt, est_from_candidates([c for c in bp_cands if c.confidence >= tau]))

    # --- VAGI 主系统 + 消融 + 条件对照 ---
    cfg = systems_cfg["vagi"]
    range_cfg = _restrict_copy(cfg)
    range_cfg.instrument_range = (55, 100)
    for name, conf_cands, ccfg in (
            ("vagi_full", both, cfg),
            ("vagi_no_fit", both, cfg.with_ablations(harmonic_fit=False)),
            ("vagi_no_cont", both, cfg.with_ablations(continuity=False)),
            ("vagi_no_fusion", bp_cands, _restrict(cfg, ("basic_pitch",))),
            ("vagi_range", both, range_cfg)):
        est, extra = vagi_estimates(audio, conf_cands, ccfg)
        row[name] = {**eval_system(gt, est), **extra}
    return row


def _restrict_copy(cfg: VagiConfig) -> VagiConfig:
    """深拷贝副本(不污染主配置)。"""
    import copy

    return copy.deepcopy(cfg)


def _restrict(cfg: VagiConfig, sources: tuple[str, ...]) -> VagiConfig:
    """来源受限配置副本(消融: 去跨模型融合)。"""
    import copy

    c = copy.deepcopy(cfg)
    c.candidate_sources = sources
    return c


def run_phase(phase: str) -> int:
    """DEV: 网格调参 + 冻结; TEST: 只用冻结协议跑一次。"""
    out_dir = OUT / phase
    out_dir.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    seeds = DEV_SEEDS if phase == "dev" else TEST_SEEDS
    clips = prepare_clips(seeds, out_dir, phase)
    if not clips:
        print("NO CLIPS — abort", flush=True)
        return 2

    # 引擎推理缓存目录与各系统共享(DEV 网格 → 终评复用同一份候选)
    rows: list[dict] = []
    if phase == "dev":
        # Step 1: 默认配置跑全部 DEV clips(收集 BP per-threshold 指标与 VAGI 网格)
        grid_rows = _dev_grid(clips, out_dir)
        frozen = _freeze_from_dev(grid_rows, clips, out_dir)
        frozen_path = _frozen_path()
        frozen_path.write_text(json.dumps(frozen, indent=1, ensure_ascii=False))
        print("FROZEN_PROTOCOL", json.dumps(frozen["chosen"], ensure_ascii=False),
              flush=True)
        systems_cfg = {"vagi": _vagi_cfg_from_frozen(frozen),
                       "bp_tuned": frozen["chosen"]["bp"],
                       "simple_tau": frozen["chosen"]["simple_tau"]}
    else:
        frozen_path = _frozen_path()
        if not frozen_path.is_file():
            print("TEST phase requires frozen protocol "
                  f"{frozen_path} (run --phase dev first)", flush=True)
            return 2
        frozen = json.loads(frozen_path.read_text())
        systems_cfg = {"vagi": _vagi_cfg_from_frozen(frozen),
                       "bp_tuned": frozen["chosen"]["bp"],
                       "simple_tau": frozen["chosen"]["simple_tau"]}

    for clip in clips:
        t0 = time.perf_counter()
        row = evaluate_clip(clip, systems_cfg, out_dir)
        row["eval_sec"] = round(time.perf_counter() - t0, 2)
        rows.append(row)
        print(f"[{phase}] {row['clip_id']} {row['instrument']}: "
              f"bp_def={row['bp_default']['onset_f1']} "
              f"vagi={row['vagi_full']['onset_f1']}", flush=True)

    summary = aggregate(rows)
    report = {
        "task": "vagi_benchmark (VS-Transcribe, V1.0 R5)",
        "phase": phase,
        "honest_scope": (
            "Data layer A: FluidSynth-rendered controlled audio (real SF2, "
            "synthetic audio, NOT real recordings). Data layer B: MAESTRO "
            "real recordings when egress allows, else BLOCKED (recorded "
            "honestly). Engines: real inference (Basic Pitch ONNX + Transkun "
            "isolated venv). Tuning ONLY on DEV; TEST ran once with frozen "
            "protocol."),
        "repo_sha": _repo_sha(),
        "job_id": os.environ.get("SLURM_JOB_ID"),
        "egress": check_egress(),
        "frozen_protocol": frozen["chosen"] if phase == "dev" else frozen.get("chosen"),
        "transkun_note": "Transkun is a piano AMT model; violin clips are "
                         "out-of-domain for it (reported as-is, no cherry-picking).",
        "peak_memory_mb": _peak_rss_mb(),
        "summary": summary,
        "rows": rows,
    }
    out_json = out_dir / "report.json"
    out_json.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    # 小结归档(小 JSON 入 Git); 冒烟模式不触碰正式归档(防污染协议证据)
    compact = {k: report[k] for k in ("task", "phase", "repo_sha", "job_id",
                                      "egress", "frozen_protocol",
                                      "transkun_note", "peak_memory_mb",
                                      "summary")}
    suffix = "dev" if phase == "dev" else "test"
    if _smoke_mode():
        (out_dir / f"vagi_{suffix}_smoke.json").write_text(
            json.dumps(compact, indent=1, ensure_ascii=False))
    else:
        (RESULTS_DIR / f"vagi_{suffix}.json").write_text(
            json.dumps(compact, indent=1, ensure_ascii=False))
        _write_md(compact, phase)
    print("WROTE", out_json, flush=True)
    return 0


def _role_of(clip: dict) -> str:
    """兼容读取(角色已由 prepare_clips 过滤; 保留便于诊断)。"""
    return clip.get("phase_role", "dev")


def _dev_grid(clips: list[dict], out_dir: Path) -> list[dict]:
    """DEV 网格: BP 阈值 × simple τ × VAGI 权重, 只看 DEV(调参纪律)。"""
    grid_rows = []
    for clip in clips:
        wav = Path(clip["wav"])
        audio = load_audio(wav)
        gt = clip["gt_events"]
        entry: dict = {"clip_id": clip["clip_id"], "instrument": clip["instrument"]}
        # BP 阈值网格(真实推理 + 缓存)
        bp_by_thr = {}
        for ot, ft in BP_GRID:
            cands, _meta = bp_inference_cached(wav, ot, ft, out_dir,
                                               clip["clip_id"])
            bp_by_thr[(ot, ft)] = cands
            entry[f"bp_{ot}_{ft}"] = eval_system(
                gt, est_from_candidates(cands))["onset_f1"]
        try:
            tk_cands, _ = transkun_inference_cached(wav, out_dir,
                                                    clip["clip_id"])
        except RuntimeError as exc:
            entry["transkun_status"] = f"BLOCKED/FAILED: {exc}"[:200]
            tk_cands = []
        entry["transkun_f1"] = eval_system(
            gt, est_from_candidates(tk_cands))["onset_f1"]
        # simple τ 网格(默认 BP 候选)
        bp_def = bp_by_thr[(0.5, 0.3)]
        for tau in SIMPLE_TAU_GRID:
            entry[f"simple_{tau}"] = eval_system(
                gt, est_from_candidates(
                    [c for c in bp_def if c.confidence >= tau]))["onset_f1"]
        # VAGI 网格(每个组合跑全部 DEV clips)
        both = bp_def + tk_cands
        for g in VAGI_GRID:
            cfg = VagiConfig(tau=g["tau"], w_comp=g["w_comp"],
                             fit_target=g["fit_target"])
            est, _ = vagi_estimates(audio, both, cfg)
            entry[f"vagi_{g['tau']}_{g['w_comp']}_{g['fit_target']}"] = \
                eval_system(gt, est)["onset_f1"]
        grid_rows.append(entry)
        print(f"[dev-grid] {entry['clip_id']}: tk={entry['transkun_f1']}",
              flush=True)
    return grid_rows


def _freeze_from_dev(grid_rows: list[dict], clips: list[dict],
                     out_dir: Path) -> dict:
    """DEV 网格 → 冻结协议(取各系统最优; VAGI 取网格最优组合)。"""
    def mean(key: str) -> float:
        vals = [r[key] for r in grid_rows if key in r]
        return float(np.mean(vals)) if vals else 0.0

    best_bp = max(BP_GRID, key=lambda t: mean(f"bp_{t[0]}_{t[1]}"))
    best_tau = max(SIMPLE_TAU_GRID, key=lambda t: mean(f"simple_{t}"))
    best_vagi = max(VAGI_GRID, key=lambda g: mean(
        f"vagi_{g['tau']}_{g['w_comp']}_{g['fit_target']}"))
    return {"chosen": {"bp": {"onset_thr": best_bp[0], "frame_thr": best_bp[1]},
                       "simple_tau": best_tau,
                       "vagi": best_vagi,
                       "vagi_weights_frozen": VagiConfig(
                           tau=best_vagi["tau"],
                           w_comp=best_vagi["w_comp"],
                           fit_target=best_vagi["fit_target"]).as_dict()},
            "dev_clips": [r["clip_id"] for r in grid_rows],
            "dev_grid_mean_f1": {f"bp_{t[0]}_{t[1]}": round(mean(f"bp_{t[0]}_{t[1]}"), 4)
                                 for t in BP_GRID}
            | {f"simple_{t}": round(mean(f"simple_{t}"), 4)
               for t in SIMPLE_TAU_GRID}
            | {f"vagi_{g['tau']}_{g['w_comp']}_{g['fit_target']}":
               round(mean(f"vagi_{g['tau']}_{g['w_comp']}_{g['fit_target']}"), 4)
               for g in VAGI_GRID}
            | {"transkun": round(mean("transkun_f1"), 4)},
            }


def _vagi_cfg_from_frozen(frozen: dict) -> VagiConfig:
    v = frozen["chosen"]["vagi"]
    return VagiConfig(tau=v["tau"], w_comp=v["w_comp"],
                      fit_target=v["fit_target"])


def aggregate(rows: list[dict]) -> dict:
    """跨 clip 聚合(总体 + 分乐器): 各系统 mean onset F1 / onset-offset F1
    / P / R / FP / FN 与 VAGI 平均 RTF。"""
    import collections

    systems = ["bp_default", "bp_tuned", "transkun", "simple_thresh",
               "vagi_full", "vagi_no_fit", "vagi_no_cont", "vagi_no_fusion",
               "vagi_range"]
    out: dict = {"overall": {}, "by_instrument": {}}
    keys = ("onset_f1", "onset_offset_f1", "onset_precision", "onset_recall",
            "fp", "fn")
    groups = collections.defaultdict(list)
    for r in rows:
        groups["all"].append(r)
        groups[r["instrument"]].append(r)
    for g, rs in groups.items():
        table = {}
        for s in systems:
            vals = [r.get(s) for r in rs if isinstance(r.get(s), dict)]
            if not vals:
                continue
            table[s] = {k: round(float(np.mean(
                [v.get(k, 0) for v in vals])), 4) for k in keys}
            if s.startswith("vagi"):
                table[s]["mean_rtf"] = round(float(np.mean(
                    [v.get("vagi_rtf", 0) for v in vals])), 4)
        if g == "all":
            out["overall"] = table
        else:
            out["by_instrument"][g] = table
    return out


def _repo_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(REPO),
                              capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except Exception:
        return "unknown"


def _peak_rss_mb() -> float:
    try:
        import resource

        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    except Exception:
        return 0.0


def _write_md(compact: dict, phase: str) -> None:
    s = compact["summary"]["overall"]
    lines = [f"# VAGI 基准小结({phase} 阶段)", "",
             f"- repo SHA: `{compact['repo_sha']}` / JobID: "
             f"{compact['job_id']}", "",
             "## 总体(onset F1 @±50ms / onset-offset F1)", "",
             "| 系统 | onset F1 | on-off F1 | P | R | FP | FN |", "|---|---|---|---|---|---|---|"]
    for name, v in s.items():
        lines.append(f"| {name} | {v['onset_f1']} | {v['onset_offset_f1']} | "
                     f"{v['onset_precision']} | {v['onset_recall']} | "
                     f"{v['fp']} | {v['fn']} |")
    lines += ["", "## 诚实边界", "",
              f"- 外网出口: {compact['egress']}",
              f"- 峰值内存: {compact['peak_memory_mb']} MB(进程级)",
              "- Transkun 为钢琴模型, 小提琴 clip 属 out-of-domain, 如实报告",
              "- 数据层 A 为 FluidSynth 真实 SF2 渲染(合成音频, 非真实录音)"]
    if compact.get("frozen_protocol"):
        lines += ["", "## 冻结协议", "", "```json",
                  json.dumps(compact["frozen_protocol"], indent=1),
                  "```"]
    (RESULTS_DIR / f"vagi_{phase}_summary.md").write_text("\n".join(lines))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["dev", "test"], required=True)
    sys.exit(run_phase(ap.parse_args().phase))
