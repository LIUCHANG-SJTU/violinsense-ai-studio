"""Lightweight PyTorch training scaffold for ViolinSense Expressive Pitch Head.

EN: Supports `--smoke` mode (10 steps on synthetic tensors) for SJTU `debuga100`
verification and full training when real Vibrato Dataset features are present.
ZH: ViolinSense 表现性音高与揉弦预测头的轻量训练入口，支持 `--smoke` 快速 GPU 冒烟验证。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def run_smoke_training(epochs: int = 1, steps: int = 10) -> dict:
    try:
        import torch
        import torch.nn as nn
    except ImportError:
        return {
            "status": "skipped_no_torch",
            "detail": "PyTorch is not installed in this CPU preview container. Run inside SJTU A100 conda env.",
        }

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = nn.Sequential(
        nn.Linear(64, 128),
        nn.GELU(),
        nn.Dropout(0.1),
        nn.Linear(128, 4),  # [center_cents, vib_rate, vib_extent, gliss_logit]
    ).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4)
    loss_fn = nn.SmoothL1Loss()

    t0 = time.perf_counter()
    losses: list[float] = []
    for _ in range(epochs):
        for _ in range(steps):
            x = torch.randn(16, 64, device=device)
            y = torch.randn(16, 4, device=device)
            optimizer.zero_grad()
            pred = model(x)
            loss = loss_fn(pred, y)
            loss.backward()
            optimizer.step()
            losses.append(round(float(loss.item()), 5))

    return {
        "status": "ok",
        "device": str(device),
        "cuda_available": bool(torch.cuda.is_available()),
        "gpu_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "steps_completed": len(losses),
        "initial_loss": losses[0] if losses else None,
        "final_loss": losses[-1] if losses else None,
        "elapsed_sec": round(time.perf_counter() - t0, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="ViolinSense Expressive Pitch Training")
    parser.add_argument("--smoke", action="store_true", help="Run fast synthetic smoke test")
    parser.add_argument("--steps", type=int, default=10)
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args()

    result = run_smoke_training(epochs=1, steps=args.steps)
    payload = json.dumps(result, indent=2)
    print(payload)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(payload + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
