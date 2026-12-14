#!/bin/bash
#SBATCH -J vs-dl
#SBATCH -p 64c512g
#SBATCH -t 03:00:00
#SBATCH -c 8
#SBATCH --mem=32G
#SBATCH -o logs/dl_%j.out
#SBATCH -e logs/dl_%j.err

# ViolinSense 模型下载作业(Qwen2.5-Omni-7B-AWQ + Ace-Step1.5, 官方魔搭通道)
# ViolinSense model download job via official ModelScope channel.
# - 独立下载环境 ~/venvs/vsdl (不碰其他项目环境)
# - 先 config.json 试点,通过后才下权重;断点续传由 ms-hub tracker 支持
# - 可重复提交: 重跑自动续传,不做破坏性操作
# Usage: sbatch scripts/download_models.sbatch   (repo root)

set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs "$HOME/violinsense/incoming"

MSHUB=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsdl/bin/ms-hub
INCOMING="$HOME/violinsense/incoming"
QWEN_DIR="$INCOMING/Qwen2.5-Omni-7B-AWQ"
ACE_DIR="$INCOMING/Ace-Step1.5"

echo "== [0/4] channel pilot: config.json only =="
"$MSHUB" download Qwen/Qwen2.5-Omni-7B-AWQ \
  --local-dir "$QWEN_DIR" \
  --include config.json \
  --tracker-path "$INCOMING/.qwen.tracker.json"
test -s "$QWEN_DIR/config.json" || { echo "PILOT_FAILED: config.json missing"; exit 2; }
echo "PILOT_OK: $(wc -c < "$QWEN_DIR/config.json") bytes"

echo "== [1/4] Qwen/Qwen2.5-Omni-7B-AWQ full snapshot =="
"$MSHUB" download Qwen/Qwen2.5-Omni-7B-AWQ \
  --local-dir "$QWEN_DIR" \
  --max-workers 4 \
  --tracker-path "$INCOMING/.qwen.tracker.json"

echo "== [2/4] ACE-Step/Ace-Step1.5 full snapshot =="
"$MSHUB" download ACE-Step/Ace-Step1.5 \
  --local-dir "$ACE_DIR" \
  --max-workers 4 \
  --tracker-path "$INCOMING/.acestep.tracker.json"

echo "== [3/4] du summary =="
du -sh "$QWEN_DIR" "$ACE_DIR"

echo "== [4/4] manifest + sha256 verification =="
V=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsdl/bin/python
"$V" scripts/verify_model_download.py \
  --repo-id Qwen/Qwen2.5-Omni-7B-AWQ \
  --local-dir "$QWEN_DIR" \
  --report "$INCOMING/verify_qwen_omni_7b_awq.json"
"$V" scripts/verify_model_download.py \
  --repo-id ACE-Step/Ace-Step1.5 \
  --local-dir "$ACE_DIR" \
  --report "$INCOMING/verify_ace_step_1_5.json"

echo "DOWNLOAD_ALL_OK"
