"""R6.3 P0-C: ACE-Step CPU Pilot — 分阶段诚实判定(最小真实生成优先)。

阶段:
  S1 handler init device="cpu"(全链: DiT+LM+VAE) — CUDA 硬编码/专用算子
     逐项如实记录
  S2 LM CPU 加载 + 语义生成(独立验证 LM 部分)
  S3 最短真实生成(handler 支持的最短 duration)→ 真实可播放 WAV
  S4 15s 纯音乐(性能允许时; 由 S3 的 RTF 决定)
失败即记录 traceback, 不 mock 不占位。报告原子写。
"""
import json
import os
import time
import traceback
from pathlib import Path

import sys as _sys
ACE_REPO = Path.home() / "violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"
_sys.path.insert(0, str(ACE_REPO))

OUT_DIR = Path(os.environ.get("PILOT_OUT", "/tmp/cpu_pilot_ace"))
OUT_DIR.mkdir(parents=True, exist_ok=True)
report = {"model": "ace_step_1_5", "device": "cpu", "stages": []}


def stage(name):
    def deco(fn):
        t0 = time.time()
        try:
            info = fn()
            report["stages"].append({"stage": name, "ok": True,
                                     "seconds": round(time.time() - t0, 1),
                                     "info": str(info)[:400]})
            print(f"[PASS] {name}: {str(info)[:200]}", flush=True)
        except Exception as exc:  # noqa: BLE001
            report["stages"].append({"stage": name, "ok": False,
                                     "seconds": round(time.time() - t0, 1),
                                     "error": f"{type(exc).__name__}: {exc}",
                                     "traceback": traceback.format_exc()[-900:]})
            print(f"[FAIL] {name}: {type(exc).__name__}: {str(exc)[:200]}", flush=True)
        finally:
            tmp = str(OUT_DIR / "cpu_pilot_ace_report.json") + ".tmp"
            with open(tmp, "w") as f:
                json.dump(report, f, ensure_ascii=False, indent=1)
            os.replace(tmp, OUT_DIR / "cpu_pilot_ace_report.json")
    return deco


def _handler(device="cpu"):
    # 真实 API(smoke_ace_step.py 同源): AceStepHandler.initialize_service
    from acestep.handler import AceStepHandler
    dit = AceStepHandler()
    MODEL_ROOT = Path.home() / "violinsense/incoming/Ace-Step1.5"
    info, ok = dit.initialize_service(
        project_root=str(ACE_REPO),
        config_path=str(MODEL_ROOT / "acestep-v15-turbo"),
        vae_checkpoint=str(MODEL_ROOT / "vae"),
        device=device,
        offload_to_cpu=True,   # CPU 节点显存无 GPU — 组件全驻 CPU
    )
    return dit, ok, (info, MODEL_ROOT)


HANDLER = {}


@stage("S1_handler_cpu_init")
def s1():
    h, ok, info = _handler("cpu")
    HANDLER["h"] = h
    assert ok, f"init ok=False: {str(info)[:300]}"
    return f"handler cpu init ok: {str(info)[:150]}"


@stage("S2_lm_cpu_semantic")
def s2():
    # LM CPU 加载独立验证
    from acestep.llm_inference import LLMHandler
    MODEL_ROOT = Path.home() / "violinsense/incoming/Ace-Step1.5"
    llm = LLMHandler()
    llm.initialize(checkpoint_dir=str(MODEL_ROOT),
                   lm_model_path="acestep-5Hz-lm-1.7B",
                   backend="pt", device="cpu")
    HANDLER["llm"] = llm
    return f"LM cpu loaded: {type(llm).__name__}"


@stage("S3_min_generation")
def s3():
    # 真实 API 调用(smoke 同源): generate_music(dit, llm, params, config, save_dir)
    from acestep.inference import GenerationConfig, GenerationParams, generate_music
    dit = HANDLER.get("h")
    llm = HANDLER.get("llm")
    assert dit is not None and llm is not None, "S1/S2 需先成功"
    out_dir = OUT_DIR / "gen_min"
    t0 = time.time()
    result = generate_music(
        dit, llm,
        params=GenerationParams(caption="warm solo piano, gentle, acoustic",
                                duration=10, seed=7),
        config=GenerationConfig(batch_size=1, audio_format="wav"),
        save_dir=str(out_dir),
    )
    dt = time.time() - t0
    paths = [a["path"] for a in getattr(result, "audios", [])] if getattr(result, "success", False) else []
    assert paths and Path(paths[0]).is_file(), f"no audio: {str(result)[:300]}"
    import soundfile as sf
    import numpy as _np
    data, sr = sf.read(paths[0])
    assert _np.isfinite(data.astype(float)).all(), "non-finite samples"
    rms = float(_np.sqrt((data.astype(float) ** 2).mean()))
    assert rms > 1e-4, f"silent output rms={rms}"
    rtf = dt / (len(data) / sr)
    return f"wav={paths[0]} sr={sr} dur={len(data)/sr:.1f}s rms={rms:.3f} rtf={rtf:.2f}"


@stage("S4_15s_music")
def s4():
    # 仅当 S3 RTF 允许(否则标 SKIPPED_RTF, 不硬跑)
    prev = [st for st in report["stages"] if st["stage"] == "S3_min_generation"]
    if not (prev and prev[0]["ok"]):
        return "SKIPPED: S3 failed"
    import re
    m = re.search(r"rtf=([\d.]+)", prev[0]["info"])
    rtf = float(m.group(1)) if m else 99
    if rtf > 25:
        return f"SKIPPED_RTF: rtf={rtf} too slow for 15s on this node"
    from acestep.inference import GenerationConfig, GenerationParams, generate_music
    dit = HANDLER.get("h")
    llm = HANDLER.get("llm")
    out_dir = OUT_DIR / "gen_15s"
    t0 = time.time()
    result = generate_music(
        dit, llm,
        params=GenerationParams(caption="upbeat jazz piano trio, swung rhythm",
                                duration=15, bpm=140, seed=42),
        config=GenerationConfig(batch_size=1, audio_format="wav"),
        save_dir=str(out_dir),
    )
    dt = time.time() - t0
    paths = [a["path"] for a in getattr(result, "audios", [])] if getattr(result, "success", False) else []
    assert paths and Path(paths[0]).is_file(), f"no audio: {str(result)[:200]}"
    return f"15s wav={paths[0]} seconds={dt:.0f}"


def main():
    for st in (s1, s2, s3, s4):
        st()
    ok = any(st["ok"] for st in report["stages"] if st["stage"].startswith("S3"))
    report["verdict"] = ("CPU_GENERATION_OK" if ok else "CPU_GENERATION_BLOCKED")
    print("ACE_CPU_PILOT_VERDICT:", report["verdict"], flush=True)


if __name__ == "__main__":
    main()
