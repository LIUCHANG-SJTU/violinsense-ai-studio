#!/bin/bash
#SBATCH -J cpu-audit
#SBATCH -p 64c512g
#SBATCH -t 00:10:00
#SBATCH -c 8
#SBATCH --mem=8G
#SBATCH -o /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/cpu_audit_%j.out
set -uo pipefail
echo "== node =="; hostname; echo "== lscpu model =="; lscpu | grep -E "Model name|Socket|Core|Thread|NUMA node\(s\)|NUMA node[0-9]"
echo "== key flags =="; grep -o -m1 -wE "avx2|avx512f|avx512_bf16|amx_bf16|amx_int8|avx_vnni|avx512_vnni" /proc/cpuinfo | sort -u
grep -o -m1 "avx2" /proc/cpuinfo | head -1; grep -o -m1 "avx512f" /proc/cpuinfo | head -1
echo "== mem =="; free -g | head -2
echo "== torch cpu backends (vsomni) =="
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python - <<'PYEOF'
import torch
print("torch", torch.__version__, "cuda_available", torch.cuda.is_available())
print("mkldnn", torch.backends.mkldnn.is_available(), "mkl", torch.backends.mkl.is_available())
print("threads", torch.get_num_threads(), torch.get_num_interop_threads())
import platform; print("cpu", platform.processor())
PYEOF
echo "== job timing =="; echo "submit→start wait recorded by sbatch: see sacct"
