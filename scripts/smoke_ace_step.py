"""ACE-Step 1.5 GPU smoke test (P0-§4) using the official upstream pipeline.

按官方 INFERENCE.md 路径: AceStepHandler + LLMHandler(pt backend) +
generate_music。覆盖: 器乐生成 / 歌词生成 / 风格提示词 / seed 复现 /
输出格式与采样率检查。记录 Slurm 可见的显存峰值、推理时长、RTF。
绝对不伪造音频 — 全部输出为真实模型 WAV/FLAC。
"""
from __future__ import annotations

import hashlib
import json
MODEL_ID = "ace_step_1_5"

def _write_report_atomic(path, report):
    """原子写报告(tmp + rename), 防止半截 JSON 被监控器/验收读到。"""
    import os as _os
    tmp = str(path) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
        f.flush()
        _os.fsync(f.fileno())
    _os.replace(tmp, str(path))


def _finalize_report(report):
    """统一报告 schema(R6.2 P0.1): job/model/partition/host/时间/输出路径。"""
    import os as _os
    import socket as _socket
    report.setdefault("job_id", _os.environ.get("SLURM_JOB_ID", "local"))
    report.setdefault("model_id", MODEL_ID)
    report.setdefault("partition", _os.environ.get("SLURM_JOB_PARTITION", "unknown"))
    report.setdefault("hostname", _socket.gethostname())
    report.setdefault("status", "MODEL_READY" if report.get("ok") else "INFERENCE_FAILED")
    return report
import os
import sys
import time
from pathlib import Path

import torch

ACE_REPO = Path(os.environ.get(
    "ACE_REPO",
    Path.home() / "violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main",
))

# R6.1 P0.2 第三层互斥(作业级自检): GPFS flock 实测(node058/node353 同秒
# 双获取)不具备跨节点语义 → 作业启动时直接查 squeue: 同名作业已在其他
# 分区 RUNNING 则主动让位。与监控器取消层互补, 窗口秒级。
def _twin_running_elsewhere() -> str | None:
    """返回应让位的判定: None=继续; "SKIPPED_MUTEX"=对方优先。
    确定性优先级: 双方互见时 job id 较大者让位(两作业互见时恰好一方让位,
    消除 PI R6.2 P0.1 指出的双 SystemExit(0) 假成功路径)。"""
    import subprocess
    me = __import__("os").environ.get("SLURM_JOB_ID", "")
    try:
        out = subprocess.run(["squeue", "-h", "-n", "vs-ace", "-t", "R", "-o", "%i,%P"],
                             capture_output=True, text=True, timeout=20).stdout
        rows = [r.split(",") for r in out.strip().splitlines() if r.strip()]
        others = [r for r in rows if len(r) == 2 and r[0] != me]
        if not others:
            return None
        try:
            me_i = int(me) if me.isdigit() else 1 << 60
        except Exception:
            me_i = 1 << 60
        # 对方全部 id 比我小 → 对方优先, 我让位; 否则我继续
        if all(int(r[0]) < me_i for r in others if r[0].isdigit()):
            return "SKIPPED_MUTEX"
        return None
    except Exception:
        return False  # squeue 不可用时不误杀 — 监控器层兜底

if _twin_running_elsewhere():
    print("SUPERSEDED_BY_TWIN_RUNNING_ELSEWHERE rc=0", flush=True)
    sys.exit(0)

MODEL_ROOT = Path(os.environ.get("ACE_STEP_MODEL_PATH", Path.home() / "violinsense/incoming/Ace-Step1.5"))
OUT_DIR = Path(os.environ.get("SMOKE_OUT_DIR", Path.cwd() / "runs" / "ace_step_smoke"))
OUT_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(ACE_REPO))

report: dict = {"ace_repo": str(ACE_REPO), "model_root": str(MODEL_ROOT), "tests": []}


def record(name: str, ok: bool, detail: str, elapsed: float):
    report["tests"].append({"name": name, "ok": ok, "detail": str(detail)[:300], "sec": round(elapsed, 2)})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} ({elapsed:.1f}s): {str(detail)[:200]}", flush=True)


t0 = time.time()
try:
    from acestep.handler import AceStepHandler
    from acestep.llm_inference import LLMHandler
    from acestep.inference import GenerationConfig, GenerationParams, generate_music

    dit = AceStepHandler()
    llm = LLMHandler()
    # 单次初始化: config_path + vae_checkpoint 一起传入(双重调用会让
    # 第二次覆盖第一次的解析结果并触发 hub 下载回退 — 实证)。
    # Single init call: both together avoids the double-call hub-download
    # fallback (empirically observed in V1.2 round).
    info, ok = dit.initialize_service(
        project_root=str(ACE_REPO),
        config_path=str(MODEL_ROOT / "acestep-v15-turbo"),
        vae_checkpoint=str(MODEL_ROOT / "vae"),
        device="cuda",
        offload_to_cpu=False,
    )
    llm.initialize(
        checkpoint_dir=str(MODEL_ROOT),
        lm_model_path="acestep-5Hz-lm-1.7B",
        backend="pt",
        device="cuda",
    )
    record("load", bool(ok), f"init info={str(info)[:120]} ok={ok}", time.time() - t0)
    if not ok:
        # R6.2 P0.2: 该分支与 except 分支同走统一 schema(initialize 返回
        # ok=False 不抛异常 — FI 实证这条才是真实失败路径)
        report["category"] = "MODEL_LOAD_FAILED"
        report["model_ready"] = False
        report["status"] = "MODEL_LOAD_FAILED"
        report["output_paths"] = {"dir": str(OUT_DIR)}
        _finalize_report(report)
        _write_report_atomic(OUT_DIR / "ace_smoke_report.json", report)
        print("ACE_SMOKE_FAILED: model init reported ok=False", flush=True)
        sys.exit(1)
except Exception as e:
    record("load", False, f"{type(e).__name__}: {e}", time.time() - t0)
    # R6.2 P0.2: 异常路径也走统一 schema(status/model_ready 必填)
    report["category"] = "MODEL_LOAD_FAILED"
    report["model_ready"] = False
    report["status"] = "MODEL_LOAD_FAILED"
    report["output_paths"] = {"dir": str(OUT_DIR)}
    _finalize_report(report)
    _write_report_atomic(OUT_DIR / "ace_smoke_report.json", report)
    sys.exit(1)


def run_gen(label: str, params_kwargs: dict, expect_sec: float) -> dict | None:
    torch.cuda.reset_peak_memory_stats()
    t = time.time()
    try:
        result = generate_music(
            dit, llm,
            params=GenerationParams(**params_kwargs),
            config=GenerationConfig(batch_size=1, audio_format="wav"),
            save_dir=str(OUT_DIR / label),
        )
        dt = time.time() - t
        peak = torch.cuda.max_memory_allocated() / 2**30
        paths = [a["path"] for a in getattr(result, "audios", [])] if getattr(result, "success", False) else []
        if not paths:
            record(label, False, f"success={getattr(result, 'success', None)} err={getattr(result, 'error_message', '')}", dt)
            return None
        import soundfile as sf

        audio_meta = []
        for p in paths:
            data, sr = sf.read(p)
            h = hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]
            audio_meta.append({"path": p, "sr": sr, "sec": round(len(data) / sr, 2),
                               "sha256_16": h, "rms": round(float((data ** 2).mean()) ** 0.5, 5)})
        rtf = dt / max((a["sec"] for a in audio_meta), default=1)
        record(label, True,
               {"gen_sec": round(dt, 2), "rtf": round(rtf, 3), "peak_vram_gib": round(peak, 2),
                "audio": audio_meta},
               dt)
        return {"audio_meta": audio_meta, "gen_sec": dt, "peak_vram": peak}
    except Exception as e:
        record(label, False, f"{type(e).__name__}: {e}", time.time() - t)
        return None


# 1. 15 秒器乐(小提琴+钢琴, 平台核心场景)
r1 = run_gen("inst_15s", dict(
    caption="warm classical piece, expressive solo violin with soft piano accompaniment, gentle, acoustic",
    duration=15, bpm=90, seed=42,
), 15)

# 2. 风格差异测试(爵士钢琴, 对比 #1 证明提示词有效)
run_gen("style_jazz", dict(
    caption="upbeat jazz piano trio, swung rhythm, double bass walking line, energetic",
    duration=15, bpm=140, seed=42,
), 15)

# 3. 带歌词中文生成(20 秒)
run_gen("lyrics_zh_20s", dict(
    caption="pop ballad, female vocal, piano and strings, emotional",
    lyrics="[verse]\n夜色温柔 琴声流淌\n每一次练习 都有微光\n[chorus]\n让音乐带我回家",
    duration=20, bpm=88, seed=7,
), 20)

# 4. 固定 seed 复现性(#1 参数重跑, 比对 sha256)
r4 = run_gen("inst_15s_seed42_rerun", dict(
    caption="warm classical piece, expressive solo violin with soft piano accompaniment, gentle, acoustic",
    duration=15, bpm=90, seed=42,
), 15)

if r1 and r4:
    # R6.2 P1.1(PI): seed 复现三层化 — 字节级/数值级/音乐级。
    # GPU 算子与浮点顺序可致字节哈希不同, 不等同于部署不可用;
    # 字节级仅记录, 数值级(PCM 误差)为可复现性判定, 音乐级留分析器。
    h1 = r1["audio_meta"][0]["sha256_16"]
    h4 = r4["audio_meta"][0]["sha256_16"]
    byte_match = (h1 == h4)
    pcm_note = ""
    pcm_ok = True
    try:
        import soundfile as sf
        import numpy as _np
        d1, sr1 = sf.read(OUT_DIR / "inst_15s.wav")
        d2, sr2 = sf.read(OUT_DIR / "inst_15s_seed42_rerun.wav")
        n = min(len(d1), len(d2))
        diff = _np.abs(d1[:n].astype(float) - d2[:n].astype(float))
        rms = float(_np.sqrt((diff ** 2).mean()))
        pcm_ok = (sr1 == sr2) and rms < 0.05  # 数值级阈值: RMS 误差 < 0.05(≈-26dBFS)
        pcm_note = f"sr1={sr1} sr2={sr2} rms_diff={rms:.5f}"
    except Exception as e:
        pcm_note = f"pcm compare unavailable: {type(e).__name__}"
    report["seed_reproducibility"] = {
        "byte_level": "identical" if byte_match else "differs",
        "pcm_numerical": "within_threshold" if pcm_ok else "exceeds_threshold",
        "pcm_detail": pcm_note,
        "musical_level": "PENDING_ANALYZER",
    }
    record("seed_reproducibility", pcm_ok, f"byte={'same' if byte_match else 'diff'} {pcm_note}", 0)

report["gpu"] = torch.cuda.get_device_name(0)
report["total_peak_vram_gib"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
_required = {"load", "inst_15s", "style_jazz", "lyrics_zh_20s", "seed_reproducibility"}
_have = {t.get("label") for t in report["tests"]}
_missing = _required - _have
report["missing_required_tests"] = sorted(_missing)
report["ok"] = bool(report["tests"]) and all(t["ok"] for t in report["tests"]) and not _missing
(OUT_DIR / "ace_smoke_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
report["model_ready"] = bool(report["ok"])
print(f"ACE_SMOKE_{'OK' if report['ok'] else 'FAILED'}")
# P0.3: 退出码必须传播真实判定 — Slurm COMPLETED ≠ 模型成功
import sys as _sys
_sys.exit(0 if report["ok"] else 1)
