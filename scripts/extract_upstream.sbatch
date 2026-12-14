#!/bin/bash
#SBATCH -J vs-ext
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/ext_%j.out
#SBATCH -e logs/ext_%j.err

# 第三方资源整理 (V0.4 P0-§3): SHA256 清单 + 完整性校验 + 安全解压 + 版本/许可证审计
# Third-party intake: sha256 manifest, zip integrity, safe extraction, license audit.
# 全部 python 逻辑走 vsdl venv(3.12) — 计算节点系统 python 只有 3.6, 不可用。
# Usage: sbatch scripts/extract_upstream.sbatch  (from violinsense-v04-clean)

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsdl/bin/python
"$PY" scripts/extract_upstream.py
echo "EXTRACT_ALL_DONE rc=$?"
