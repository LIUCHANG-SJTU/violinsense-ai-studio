"""vsace 环境 CPU 预验证(P0-3, GPU 冒烟前置门槛)。

在 CPU 节点验证 ACE-Step 官方源码 + 模型配置在 vsace 环境的全部静态前提:
pip check → 核心依赖导入 → 官方 pipeline 模块导入 → DiT config 加载
(trust_remote_code) → LM tokenizer 加载 → initialize_service 签名核对。
全部通过才允许提交 GPU 冒烟作业; 任何一步失败都如实报告并阻止提交。

CPU preflight for the ACE-Step GPU smoke (P0-3). All static prerequisites
are validated here first — a GPU job is only submitted after this passes.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ACE_REPO = Path.home() / "violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"
MODEL_ROOT = Path.home() / "violinsense/incoming/Ace-Step1.5"

report: dict = {"checks": []}


def record(name: str, ok: bool, detail: str = ""):
    report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:250]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {str(detail)[:140]}", flush=True)


# 1. pip check(依赖一致性)
r = subprocess.run([sys.executable, "-m", "pip", "check"], capture_output=True, text=True)
record("pip_check", r.returncode == 0, (r.stdout + r.stderr)[:200])

# 2. 核心依赖版本与导入
import torch  # noqa: E402
import torchaudio  # noqa: E402
import transformers  # noqa: E402
import diffusers  # noqa: E402
import soundfile  # noqa: E402
import numpy as np  # noqa: E402

ver_line = (f"python={sys.version.split()[0]} torch={torch.__version__} "
            f"torchaudio={torchaudio.__version__} transformers={transformers.__version__} "
            f"diffusers={diffusers.__version__}")
# ACE 官方约束: transformers>=4.51,<4.58; torch cu121 系
tf_ok = tuple(int(x) for x in transformers.__version__.split(".")[:2]) >= (4, 51) and \
    tuple(int(x) for x in transformers.__version__.split(".")[:2]) < (4, 58)
record("core_imports_and_versions", tf_ok and "cu121" in torch.__version__, ver_line)

# 3. 官方 pipeline 模块导入(源码路径)
sys.path.insert(0, str(ACE_REPO))
try:
    from acestep.handler import AceStepHandler  # noqa: E402
    from acestep.llm_inference import LLMHandler  # noqa: E402
    from acestep.inference import GenerationConfig, GenerationParams, generate_music  # noqa: E402

    record("official_pipeline_import", True, "acestep.handler/llm_inference/inference")
except Exception as e:
    record("official_pipeline_import", False, f"{type(e).__name__}: {e}")

# 4. DiT config 加载(trust_remote_code — 官方 auto_map 路径)
try:
    from transformers import AutoConfig

    cfg = AutoConfig.from_pretrained(
        str(MODEL_ROOT / "acestep-v15-turbo"), trust_remote_code=True
    )
    record("dit_config_load", cfg is not None,
           f"arch={getattr(cfg, 'architectures', '?')} is_turbo={getattr(cfg, 'is_turbo', '?')}")
except Exception as e:
    record("dit_config_load", False, f"{type(e).__name__}: {e}")

# 5. LM tokenizer 加载(Qwen3 系 1.7B)
try:
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(str(MODEL_ROOT / "acestep-5Hz-lm-1.7B"))
    record("lm_tokenizer_load", tok is not None, f"vocab={tok.vocab_size}")
except Exception as e:
    record("lm_tokenizer_load", False, f"{type(e).__name__}: {e}")

# 6. 模型权重文件在位(禁止下载, 只校验)
shards = {
    "dit": MODEL_ROOT / "acestep-v15-turbo/model.safetensors",
    "lm": MODEL_ROOT / "acestep-5Hz-lm-1.7B/model.safetensors",
    "vae": MODEL_ROOT / "vae/diffusion_pytorch_model.safetensors",
    "embedder": MODEL_ROOT / "Qwen3-Embedding-0.6B/model.safetensors",
}
missing = [k for k, p in shards.items() if not p.is_file()]
record("model_files_local", not missing, f"missing={missing or 'none'}")

# 7. initialize_service / initialize 签名核对(官方 API 面未漂移)
import inspect  # noqa: E402

sig_ok = True
try:
    sig1 = inspect.signature(AceStepHandler.initialize_service)
    sig2 = inspect.signature(LLMHandler.initialize)
    for needed in ("project_root", "config_path", "device", "vae_checkpoint"):
        sig_ok &= needed in sig1.parameters
    for needed in ("checkpoint_dir", "lm_model_path", "backend", "device"):
        sig_ok &= needed in sig2.parameters
    record("pipeline_init_signatures", sig_ok, f"ok={sig_ok}")
except Exception as e:
    record("pipeline_init_signatures", False, f"{type(e).__name__}: {e}")

# 8. torch CPU 前向冒烟(与 GPU 无关的算子路径)
try:
    x = torch.randn(64, 64)
    _ = (x @ x).sum().item()
    record("torch_cpu_math", True, torch.__version__)
except Exception as e:
    record("torch_cpu_math", False, f"{type(e).__name__}: {e}")

report["ok"] = all(c["ok"] for c in report["checks"])
out = Path.home() / "violinsense/violinsense-v04-clean/runs/vsace_preflight_report.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(report, ensure_ascii=False, indent=1))
print(f"VSPACE_PREFLIGHT_{'OK' if report['ok'] else 'FAILED'}")
sys.exit(0 if report["ok"] else 1)
