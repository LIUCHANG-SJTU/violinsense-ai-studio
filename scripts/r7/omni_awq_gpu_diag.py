"""R7.0 A3: Qwen2.5-Omni AWQ GPU 兼容性定点诊断。

目标(PI R7.0 A3): 定位具体失败算子、量化格式和依赖版本 —
不再停在"transformers AWQ 断言"一句话, 而是给出:
  1. 依赖版本矩阵(transformers/autoawq/autoawq-kernels/torch/CUDA)
  2. 量化配置原样(quant_method/bits/group_size/zero_point/symmetric/异常模块)
  3. 逐张量维度审计: 哪些层的 packed in_features % group_size != 0
  4. CUDA 真实试载 + 完整 traceback(失败算子精确定位)
只用已有权重与环境, 不下载任何新模型。
EN: pinpoint the exact failing operator, quant format and dependency
versions for the Omni AWQ GPU load failure — versions matrix, raw
quantization_config, per-tensor divisibility audit, and a real CUDA
load attempt with full traceback. Existing weights/envs only.
"""
from __future__ import annotations

import json
import os
import traceback
from pathlib import Path

MODEL = Path(os.environ.get(
    "VIOLINSENSE_OMNI_AWQ_DIR",
    str(Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ")))

print("=== 1) dependency version matrix ===", flush=True)
import torch  # noqa: E402
print(f"torch={torch.__version__} cuda={torch.version.cuda} "
      f"available={torch.cuda.is_available()}", flush=True)
for mod in ("transformers", "autoawq", "awq", "optimum"):
    try:
        m = __import__(mod)
        print(f"{mod}={getattr(m, '__version__', 'unknown')}", flush=True)
    except ImportError as e:
        print(f"{mod}=IMPORT_FAIL({e})", flush=True)

print(f"\n=== 2) quantization_config (raw) ===\n{MODEL}", flush=True)
cfg = json.loads((MODEL / "config.json").read_text())
qc = cfg.get("quantization_config", {})
print(json.dumps(qc, indent=1)[:2000], flush=True)
GROUP = qc.get("group_size")
BITS = qc.get("bits")

print("\n=== 3) per-tensor divisibility audit ===", flush=True)
from safetensors import safe_open  # noqa: E402

# AWQ GEMM 布局: qweight [in/8, out], qzeros [in/group, out/8], scales [in/group, out]
# 审计: 还原 packed in_features 后 mod group_size — 非 0 即断言来源。
total_q = 0
bad = {}
for shard in sorted(MODEL.glob("*.safetensors")):
    with safe_open(str(shard), framework="pt") as f:
        for k in f.keys():
            if not k.endswith(("qweight", "qzeros", "scales")):
                continue
            total_q += 1
            shape = f.get_slice(k).get_shape()
            if k.endswith("qweight") and len(shape) == 2:
                in_feat = shape[0] * 8
                if GROUP and in_feat % GROUP != 0:
                    bad[k] = (in_feat, shape)
print(f"quant tensors scanned={total_q}", flush=True)
if bad:
    print(f"DIVISIBILITY_VIOLATIONS={len(bad)} (in_features % group_size={GROUP})",
          flush=True)
    for k, (inf, shape) in list(bad.items())[:20]:
        print(f"  {k}: packed_in={inf} shape={shape}", flush=True)
else:
    print("all quant layers divisible — assertion source is NOT raw shape",
          flush=True)

print("\n=== 4) real CUDA load attempt ===", flush=True)
try:
    from transformers import Qwen2_5OmniForConditionalGeneration
    m = Qwen2_5OmniForConditionalGeneration.from_pretrained(
        str(MODEL), torch_dtype="float16", device_map="cuda")
    print("AWQ_GPU_LOAD_OK", flush=True)
except Exception as exc:  # noqa: BLE001 — 诊断脚本必须打出完整失败链
    traceback.print_exc()
    print(f"AWQ_GPU_LOAD_FAILED {type(exc).__name__}: {str(exc)[:400]}",
          flush=True)
