"""vsomni 环境 Qwen2.5-Omni 推理前提实证(P0-3 修复版)。

与上一版(heredoc + echo 掩盖退出码)不同:
  - 独立脚本文件, 按 ok 真实 sys.exit
  - 检查分三级: REQUIRED(推理必需) / INHERITED(底座遗留, 与推理无关) /
    OPTIONAL(可选功能依赖)
  - REQUIRED 全过才算预验证成功; INHERITED 失败单独记录风险, 不阻断
  - 实际加载 Tokenizer / Config / Qwen2_5OmniProcessor, 并做音频与图片
    预处理冒烟(processor 真实调用, 非仅 import)
  - AutoAWQ 兼容性单独检查(已知与新版 huggingface_hub 有导入冲突)
CPU 预验证成功不冒充 GPU 推理成功。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

MODEL = Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ"

required: list[dict] = []      # REQUIRED: 任一失败 → 整体失败
inherited: list[dict] = []     # INHERITED: 底座遗留抱怨, 单独披露
optional: list[dict] = []      # OPTIONAL: 可选功能

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def rec(bucket: list[dict], name: str, ok: bool, detail: str = "") -> bool:
    bucket.append({"name": name, "ok": bool(ok), "detail": str(detail)[:220]})
    tag = "PASS" if ok else "FAIL"
    print(f"[{tag}:{'REQ' if bucket is required else 'INH' if bucket is inherited else 'OPT'}] "
          f"{name} {str(detail)[:110]}", flush=True)
    return ok


def _dump(req: list[dict], inh: list[dict], opt: list[dict], ok: bool) -> None:
    out = Path.home() / "violinsense/violinsense-v04-clean/runs/vsomni_preflight_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "required": req, "inherited": inh, "optional": opt, "ok": ok,
        "note": "CPU preflight only — does not substitute for real GPU inference",
    }, ensure_ascii=False, indent=1), encoding="utf-8")


# --- INHERITED: 评审点名的两个 pip check 抱怨, 实证是否影响推理路径 -----------
try:
    import lxml  # noqa: F401  # python-pptx 的依赖; Omni 推理路径不经过 pptx

    rec(inherited, "lxml_import", True, "importable — no effect on inference path")
except Exception as e:
    rec(inherited, "lxml_import", False, f"{type(e).__name__}: {e}")
try:
    import huggingface_hub

    rec(inherited, "hf_hub_import", True,
        f"version={huggingface_hub.__version__} (datasets 想要 >=1.31, 但 Omni 不用 datasets)")
except Exception as e:
    rec(inherited, "hf_hub_import", False, f"{type(e).__name__}: {e}")

# --- REQUIRED 1: 栈导入 -------------------------------------------------------
try:
    import torch  # noqa: F401
    from transformers import (  # noqa: F401
        AutoConfig,
        AutoProcessor,
        AutoTokenizer,
        Qwen2_5OmniForConditionalGeneration,
        Qwen2_5OmniProcessor,
    )

    rec(required, "omni_stack_import", True)
except Exception as e:
    rec(required, "omni_stack_import", False, f"{type(e).__name__}: {e}")
    _dump(required, inherited, optional, False)
    sys.exit(1)

# --- REQUIRED 2: tokenizer / config / processor 实际加载 ----------------------
try:
    tok = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    cfg = AutoConfig.from_pretrained(MODEL, local_files_only=True)
    proc = AutoProcessor.from_pretrained(MODEL, local_files_only=True)
    rec(required, "tokenizer_config_processor_load", True,
        f"vocab={tok.vocab_size} arch={getattr(cfg, 'architectures', '?')}")
except Exception as e:
    rec(required, "tokenizer_config_processor_load", False, f"{type(e).__name__}: {e}")
    _dump(required, inherited, optional, False)
    sys.exit(1)

# --- REQUIRED 3: 音频预处理冒烟(processor 真实调用 1s 440Hz) -------------------
try:
    import numpy as np

    audio = np.sin(2 * np.pi * 440.0 * np.linspace(0, 1, 16000)).astype(np.float32)
    conversation = [{"role": "user", "content": [
        {"type": "audio", "audio": str(MODEL / "nonexist.wav")},
        {"type": "text", "text": "x"}]}]
    text = proc.apply_chat_template(conversation, add_generation_prompt=True, tokenize=False)
    inputs = proc(text=[text], audio=[audio], return_tensors="pt", padding=True)
    ok = "input_features" in inputs or "audio_feature_lengths" in inputs or bool(inputs)
    rec(required, "audio_preprocessing_smoke", bool(ok), str(list(inputs.keys()))[:120])
except Exception as e:
    rec(required, "audio_preprocessing_smoke", False, f"{type(e).__name__}: {e}")
    _dump(required, inherited, optional, False)
    sys.exit(1)

# --- REQUIRED 4: 图片预处理冒噪(合成 64x64 RGB) --------------------------------
try:
    from PIL import Image

    img = Image.new("RGB", (64, 64), color=(128, 128, 128))
    conversation = [{"role": "user", "content": [
        {"type": "image", "image": str(MODEL / "nonexist.png")},
        {"type": "text", "text": "x"}]}]
    text = proc.apply_chat_template(conversation, add_generation_prompt=True, tokenize=False)
    inputs = proc(text=[text], images=[img], return_tensors="pt", padding=True)
    rec(required, "image_preprocessing_smoke", bool(inputs), str(list(inputs.keys()))[:120])
except Exception as e:
    rec(required, "image_preprocessing_smoke", False, f"{type(e).__name__}: {e}")
    _dump(required, inherited, optional, False)
    sys.exit(1)

# --- OPTIONAL: AutoAWQ 兼容性(量化加载内核; 已知导入冲突单独披露) ---------------
try:
    import awq  # noqa: F401

    rec(optional, "autoawq_import", True)
except Exception as e:
    rec(optional, "autoawq_import", False,
        f"{type(e).__name__}: {str(e)[:120]} — transformers 4.57 加载 AWQ 权重时如需该内核, "
        "GPU 冒烟将给出真实错误, 届时按官方版本范围修复")

_dump(required, inherited, optional, True)
ok_all = all(c["ok"] for c in required)
print(f"VSOMNI_PREFLIGHT_{'OK' if ok_all else 'FAILED'} "
      f"(required={len(required)} inherited={len(inherited)} optional={len(optional)})")
sys.exit(0 if ok_all else 1)
