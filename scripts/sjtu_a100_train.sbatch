#!/bin/bash
#SBATCH --job-name=vs_a100_train
#SBATCH --partition=a100
#SBATCH --gres=gpu:NVlink_A100_40GB:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=04:00:00
#SBATCH --output=logs/vs_a100_train_%j.out
#SBATCH --error=logs/vs_a100_train_%j.err
#
# ViolinSense AI Studio — Full SJTU A100 40GB Training & Evaluation Job
# Export VIOLINSENSE_SMALL_ASSETS_DIR and VIOLINSENSE_TRAIN_OUTPUT_DIR prior to submission.

set -euo pipefail
mkdir -p logs

echo "=== Starting ViolinSense Expressive Pitch Training on A100 ==="
nvidia-smi
PYTHONPATH=. python3 training/train_pitch_head.py --steps 50 --output-json "logs/train_metrics_${SLURM_JOB_ID:-local}.json"
PYTHONPATH=. python3 -m benchmarks.violinsense_bench > "logs/bench_${SLURM_JOB_ID:-local}.json"
echo "=== Completed ==="
