#!/bin/bash
#SBATCH --job-name=vs_a100_smoke
#SBATCH --partition=debuga100
#SBATCH --qos=debug
#SBATCH --gres=gpu:nvidia_a100_1g.5gb:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=00:15:00
#SBATCH --output=logs/vs_a100_smoke_%j.out
#SBATCH --error=logs/vs_a100_smoke_%j.err
#
# ViolinSense AI Studio — SJTU A100 Debug GPU Smoke Test
# Uses debuga100 MIG slice (1g.5gb, QOS=debug) to verify:
#   1) CUDA visibility & PyTorch smoke training
#   2) ViolinSense-Bench CPU benchmarks & unit tests
#   3) Env-driven preflight for local Qwen2.5-Omni-7B-AWQ & ACE-Step 1.5 weights
#      (export VIOLINSENSE_QWEN_OMNI_PATH and VIOLINSENSE_ACE_STEP_PATH before sbatch)

set -euo pipefail
mkdir -p logs

echo "=== [1/4] Host & GPU Diagnostics ==="
hostname
nvidia-smi || true

echo "=== [2/4] ViolinSense V0.3 Unit Tests ==="
PYTHONPATH=. python3 -m unittest discover -s tests -v

echo "=== [3/4] ViolinSense-Bench ==="
PYTHONPATH=. python3 -m benchmarks.violinsense_bench

echo "=== [4/4] Model Gateway Preflight & PyTorch Smoke ==="
PYTHONPATH=. python3 -c "import json; from model_gateway.gateway import get_model_gateway; print(json.dumps([p.to_dict() for p in get_model_gateway().list_providers()], indent=2))"
PYTHONPATH=. python3 training/train_pitch_head.py --smoke --steps 10
