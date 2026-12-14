"""ACE-Step 1.5 GPU smoke test (P0-§4) using the official upstream pipeline.

按官方 INFERENCE.md 路径: AceStepHandler + LLMHandler(pt backend) +
generate_music。覆盖: 器乐生成 / 歌词生成 / 风格提示词 / seed 复现 /
输出格式与采样率检查。记录 Slurm 可见的显存峰值、推理时长、RTF。
绝对不伪造音频 — 全部输出为真实模型 WAV/FLAC。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

import torch

ACE_REPO = Path(os.environ.get(
    "ACE_REPO",
    Path.home() / "violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main",
))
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
    info, ok = dit.initialize_service(
        project_root=str(ACE_REPO),
        config_path=str(MODEL_ROOT / "acestep-v15-turbo"),
        device="cuda",
        offload_to_cpu=False,
    )
    vae_path = MODEL_ROOT / "vae"
    if vae_path.exists():
        dit.initialize_service(
            project_root=str(ACE_REPO),
            config_path=str(MODEL_ROOT / "acestep-v15-turbo"),
            vae_checkpoint=str(vae_path),
            device="cuda",
        )
    llm.initialize(
        checkpoint_dir=str(MODEL_ROOT),
        lm_model_path="acestep-5Hz-lm-1.7B",
        backend="pt",
        device="cuda",
    )
    record("load", True, f"init info={str(info)[:120]} ok={ok}", time.time() - t0)
except Exception as e:
    record("load", False, f"{type(e).__name__}: {e}", time.time() - t0)
    (OUT_DIR / "ace_smoke_report.json").write_text(json.dumps(report, indent=1))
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
    h1 = r1["audio_meta"][0]["sha256_16"]
    h4 = r4["audio_meta"][0]["sha256_16"]
    report["seed_reproducible"] = (h1 == h4)
    record("seed_reproducibility", h1 == h4, f"run1={h1} run2={h4}", 0)

report["gpu"] = torch.cuda.get_device_name(0)
report["total_peak_vram_gib"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
report["ok"] = all(t["ok"] for t in report["tests"])
(OUT_DIR / "ace_smoke_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
print(f"ACE_SMOKE_{'OK' if report['ok'] else 'FAILED'}")
