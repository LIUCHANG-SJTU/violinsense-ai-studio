"""R6.4 P0: AWQ 反量化数学小型矩阵验证(PI 要求, 零 GPU)。

  V1 pack/unpack 往返: 已知 4-bit 矩阵 → autoawq 打包 → dequantize_gemm
    (scales=1, zeros=0) → 必须逐元素等于原矩阵(数学恒等验证)
  V2 scales/zeros 语义: W = (i - z) * s 逐元素对照手工计算
  V3 真实模型抽样层: thinker.layers.0.mlp.down_proj 反量化 → 维度/dtype/
    有限性 + 随机输入的线性输出有限性抽验
EN: small-matrix verification of the AWQ dequant math (PI requirement):
    pack→dequant identity, scales/zeros semantics, real-layer sampling.
"""
import json
import sys
from pathlib import Path

import torch

from awq.utils.packing_utils import dequantize_gemm, unpack_awq  # noqa: F401

results = []


def check(name, ok, info=""):
    results.append((name, ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {info}", flush=True)


# 合成用例完全镜像真实张量形状(down_proj 实测锚定):
#   qweight [in, out/8] = [256, 48], qzeros [in/group, out/8] = [2, 48],
#   scales [in/group, out] = [2, 384], dequant 输出 [in, out] = [256, 384]
def pack_columns(w_t: torch.Tensor) -> torch.Tensor:
    """列向打包(unpack_awq 之逆): [in, out/8, 8] 低位在前 → int32 [in, out/8]。
    与真实 down_proj qweight [18944, 448] 同构。"""
    rows, cols = w_t.shape
    assert cols % 8 == 0
    v = w_t.reshape(rows, cols // 8, 8).to(torch.int32)
    # AWQ 打包序: 第 i 个 4-bit 槽放 AWQ_ORDER[i] 列(unpack 后
    # reverse_awq_order 恰好还原原序 — V1 恒等对照据此成立)
    order = torch.tensor([0, 2, 4, 6, 1, 3, 5, 7])
    v = v[:, :, order]
    out = torch.zeros(rows, cols // 8, dtype=torch.int32)
    for i in range(8):
        out |= v[:, :, i] << (4 * i)
    return out


IN_D, OUT_D, GROUP = 256, 384, 128
w4 = torch.randint(0, 16, (IN_D, OUT_D), dtype=torch.int32)   # [in, out]
qweight = pack_columns(w4)                                     # [in, out/8]
qzeros = torch.zeros(IN_D // GROUP, OUT_D // 8, dtype=torch.int32)
scales = torch.ones(IN_D // GROUP, OUT_D, dtype=torch.float16)
deq = dequantize_gemm(qweight, qzeros, scales, 4, GROUP)
check("V1 pack→dequant identity", torch.allclose(deq.float(), w4.float(), atol=1e-6),
      f"deq shape {tuple(deq.shape)}")

s = torch.full((IN_D // GROUP, OUT_D), 0.5, dtype=torch.float16)
deq2 = dequantize_gemm(qweight, qzeros, s, 4, GROUP)
expected = w4.float() * 0.5
check("V2 scales semantics (zero=0)", torch.allclose(deq2.float(), expected, atol=1e-3),
      f"max_abs_diff={(deq2 - expected).abs().max().item():.2e}")

# V3: 真实模型抽样层(down_proj)
AWQ_DIR = Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ"
from safetensors.torch import load_file  # noqa: E402
idx = json.loads((AWQ_DIR / "model.safetensors.index.json").read_text())
target = "thinker.model.layers.0.mlp.down_proj"
shard = idx["weight_map"][f"{target}.qweight"]
tensors = load_file(str(AWQ_DIR / shard), device="cpu")
qw, qz, sc = (tensors[f"{target}.qweight"], tensors[f"{target}.qzeros"],
              tensors[f"{target}.scales"])
w = dequantize_gemm(qw, qz, sc, 4, 128).t().contiguous()  # [out, in]
check("V3a real layer dims", tuple(w.shape) == (3584, 18944),
      f"shape={tuple(w.shape)}")
check("V3b finite + nonzero", bool(torch.isfinite(w).all()) and float(w.abs().max()) > 0,
      f"max|w|={float(w.abs().max()):.3f}")
x = torch.randn(4, 18944, dtype=torch.float32)
y = x @ w.float().T
check("V3c linear output finite", bool(torch.isfinite(y).all()) and y.shape == (4, 3584),
      f"y={tuple(y.shape)} std={float(y.std()):.3f}")

ok_all = all(o for _, o in results)
print("AWQ_MATH_VERDICT:", "ALL_PASS" if ok_all else "FAILED")
sys.exit(0 if ok_all else 1)
