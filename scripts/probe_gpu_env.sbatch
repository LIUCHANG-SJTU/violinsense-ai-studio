#!/bin/bash
#SBATCH -J vs-probe
#SBATCH -p debuga100
#SBATCH --qos=debug
#SBATCH --gres=gpu:nvidia_a100_1g.5gb:1
#SBATCH -t 00:10:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/probe_%j.out
#SBATCH -e logs/probe_%j.err

# GPU 环境探针: 现有 MLgpu 环境的 torch/CUDA 是否满足 Qwen2.5-Omni + ACE-Step 推理
# Probe: does the existing MLgpu env (torch/CUDA/GPU) support Omni + ACE-Step inference?
# 只读检查, 不装任何东西, 不改环境。Usage: sbatch scripts/probe_gpu_env.sbatch

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

echo "== GPU assigned =="
nvidia-smi --query-gpu=index,name,memory.total,memory.free,driver_version,compute_cap --format=csv

echo "== CUDA toolkit on node =="
nvcc --version 2>/dev/null | tail -1 || ls /usr/local/ | grep -i cuda || echo "no nvcc"

echo "== MLgpu env probe =="
P=/dssg/home/acct-lyannan/cyrus.liu/miniconda3/envs/MLgpu/bin/python
"$P" - << 'EOF'
import importlib.util as u
def ver(mod):
    try:
        m = __import__(mod)
        return getattr(m, "__version__", "?")
    except Exception as e:
        return f"FAIL: {type(e).__name__}"
print("python:", ver("sys") if False else __import__("sys").version.split()[0])
print("torch:", ver("torch"))
import torch
print("torch.cuda.available:", torch.cuda.is_available())
if torch.cuda.is_available():
    print("cuda device:", torch.cuda.get_device_name(0))
    print("cuda runtime:", torch.version.cuda)
    x = torch.randn(512, 512, device="cuda")
    y = (x @ x).sum().item()
    print("matmul smoke:", "OK" if y == y else "NaN")
for m in ["transformers", "vllm", "accelerate", "soundfile", "librosa", "torchaudio", "flash_attn", "auto_gptq", "bitsandbytes", "datasets"]:
    spec = u.find_spec(m)
    if spec:
        print(f"{m}: {ver(m)}")
    else:
        print(f"{m}: -")
EOF

echo "PROBE_DONE"
