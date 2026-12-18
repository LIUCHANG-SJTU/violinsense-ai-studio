"""R6.3 P0-B: Qwen2.5-Omni-7B-AWQ 手动反量化(纯 torch/CPU, 无 CUDA kernel)。

原理(PI 指令: 反量化必须真解 AWQ 布局, 禁改 dtype 冒充):
  - AWQ GEMM 打包: qweight int32(pack 8×4bit), qzeros int32(pack 8×4bit),
    scales fp16(每 group 每输出通道); group_size=128, bits=4(读 config 的
    quantization_config)
  - 数学: 用 autoawq 自带的 dequantize_gemm(纯 torch, 与 GPU kernel 同一
    数值定义)逐层还原; 自动处理 pack 维度顺序
  - 输出: BF16 反量化副本(独立目录, ~26GB, 非上游产物 — 如实标注)
校验:
  - 每层 dequant 后 dtype/形状写回前断言
  - 全部 qweight/qzeros/scales 消费完毕, 无残留
  - 非量化张量原样拷贝
用法: python dequant_awq_manual.py <awq_dir> <out_dir>
"""
import json
import os
import sys
import time
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

AWQ_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ"
OUT_DIR = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/tmp/omni_dequant_bf16")

cfg = json.loads((AWQ_DIR / "config.json").read_text())
qc = cfg["quantization_config"]
BITS = qc.get("bits", 4)
GROUP = qc.get("group_size", 128)
ZERO_VERSION = str(qc.get("zero_point_version", qc.get("version", "GEMM")))
print(f"bits={BITS} group={GROUP} zero_version={ZERO_VERSION}", flush=True)

# autoawq 的纯 torch 反量化实现(GPU kernel 之外的参考数学)
from awq.utils.packing_utils import dequantize_gemm  # noqa: E402

idx_path = AWQ_DIR / "model.safetensors.index.json"
index = json.loads(idx_path.read_text()) if idx_path.is_file() else None
shards = sorted(set(index["weight_map"].values())) if index else ["model.safetensors"]

OUT_DIR.mkdir(parents=True, exist_ok=True)
t_all = time.time()
consumed = 0
tensors_out: dict[str, "torch.Tensor"] = {}
state: dict[str, "torch.Tensor"] = {}

for shard in shards:
    loaded = load_file(str(AWQ_DIR / shard), device="cpu")
    state.update(loaded)

print(f"loaded {len(state)} raw tensors ({sum(v.numel() for v in state.values())/1e6:.1f}M elems)", flush=True)

qw_names = [k for k in list(state.keys()) if k.endswith(".qweight")]
print(f"quantized layers: {len(qw_names)}", flush=True)

for n, qw_name in enumerate(qw_names):
    base = qw_name[: -len(".qweight")]
    qweight = state.pop(qw_name)
    qzeros = state.pop(f"{base}.qzeros")
    scales = state.pop(f"{base}.scales")
    t0 = time.time()
    w = dequantize_gemm(qweight, qzeros, scales, BITS, GROUP)
    # 契约(autoawq packing_utils): 返回 [in_features, out_features] —
    # scales 以 dim=0 repeat_interleave(group) → [in/group*group=in, out]
    # nn.Linear 权重约定 [out, in] → 转置(down_proj 实测 [18944,3584] ✓)
    w = w.t().contiguous()
    assert w.shape[1] == scales.shape[0] * GROUP, f"{base}: {w.shape} vs {scales.shape}"
    tensors_out[f"{base}.weight"] = w.to(torch.bfloat16).contiguous()
    consumed += 3
    if (n + 1) % 40 == 0:
        print(f"  dequant {n+1}/{len(qw_names)} ({time.time()-t_all:.0f}s)", flush=True)

# 非量化张量原样保留(含 bf16/fp32/embed/norm 等)
skip_prefixes = tuple()
for k, v in state.items():
    tensors_out[k] = v
consumed += len(state)

assert not any(k.endswith((".qweight", ".qzeros", ".scales")) for k in tensors_out), "quant tensors leaked"
print(f"dequant complete: {len(tensors_out)} tensors ({sum(v.numel() for v in tensors_out.values())/1e6:.1f}M elems) in {time.time()-t_all:.0f}s", flush=True)

# 分片写出(每片 ≤4GB, 与原分片结构无关)
MAX_SHARD = 4 << 30
shard_n = 0
cur: dict[str, "torch.Tensor"] = {}
cur_bytes = 0
index_map = {}
shard_files = []
names = sorted(tensors_out.keys())
for k in names:
    t = tensors_out[k]
    b = t.numel() * t.element_size()
    if cur_bytes + b > MAX_SHARD and cur:
        shard_n += 1
        fname = f"model-{shard_n:05d}-of-XXXXX.safetensors"
        save_file(cur, str(OUT_DIR / fname))
        shard_files.append(fname)
        for kk in cur:
            index_map[kk] = fname
        cur = {}
        cur_bytes = 0
    cur[k] = t
    cur_bytes += b
if cur:
    shard_n += 1
    fname = f"model-{shard_n:05d}-of-XXXXX.safetensors"
    save_file(cur, str(OUT_DIR / fname))
    shard_files.append(fname)
    for kk in cur:
        index_map[kk] = fname

# 重命名为总片数并写 index
final = {}
for i, old in enumerate(shard_files, 1):
    new = f"model-{i:05d}-of-{shard_n:05d}.safetensors"
    os.rename(OUT_DIR / old, OUT_DIR / new)
    for kk, f in index_map.items():
        if f == old:
            final[kk] = new
(OUT_DIR / "model.safetensors.index.json").write_text(
    json.dumps({"metadata": {"total_size": sum(v.numel() * v.element_size() for v in tensors_out.values())},
                "weight_map": final}, indent=1))

# 拷贝配置与分词器/处理器文件(非权重)
# R6.4-B(PI 抓出): config.json 若原样拷贝, 其中的 quantization_config
# 会让 transformers 对 BF16 副本重入 AWQ 加载路径(需 IPEX/kernels,
# pilot r2 51536167 实证) → 反量化副本必须剥离该字段
import shutil  # noqa: E402
for f in AWQ_DIR.iterdir():
    # 全部非权重文件都拷(含 .pt 如 spk_dict.pt — Omni Speaker 组件需要),
    # 但 model.safetensors.index.json 排除 — 它是 AWQ 4 分片的旧索引, 会
    # 覆盖刚写好的反量化分片索引(R6.4 第三轮实证: FileNotFoundError
    # model-00001-of-00004 即此因)
    if f.is_file() and f.suffix != ".safetensors" and f.name != "model.safetensors.index.json":
        shutil.copy2(f, OUT_DIR / f.name)
cfg_out = OUT_DIR / "config.json"
if cfg_out.is_file():
    c = json.loads(cfg_out.read_text())
    removed = c.pop("quantization_config", None)
    cfg_out.write_text(json.dumps(c, ensure_ascii=False, indent=1))
    print(f"config.json: quantization_config stripped (was: {str(removed)[:80]}...)", flush=True)

total_gb = sum(v.numel() * v.element_size() for v in tensors_out.values()) / 1e9
print(f"DEQUANT_OK dir={OUT_DIR} shards={shard_n} total={total_gb:.2f}GB time={time.time()-t_all:.0f}s", flush=True)
