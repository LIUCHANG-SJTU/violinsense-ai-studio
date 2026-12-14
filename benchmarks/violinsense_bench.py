"""ViolinSense-Bench — Runnable CPU Research Benchmark Suite."""
from __future__ import annotations

import json
import time
from typing import Any

from benchmarks.generate_fixtures import (
    build_alignment_scenario,
    build_guitar_arpeggio_phrase,
    build_vibrato_frames,
)
from engines.guitar.fingering import greedy_guitar_fingering, optimize_guitar_fingering
from engines.score_following.online_align import CausalScoreFollower
from engines.violin.expressive_pitch import analyze_expressive_pitch


def benchmark_expressive_pitch() -> dict[str, Any]:
    t0 = time.perf_counter()
    gt_offset = 4.0
    gt_rate = 5.8
    gt_extent = 28.0
    frames = build_vibrato_frames(
        center_midi=69.0,
        offset_cents=gt_offset,
        vibrato_rate_hz=gt_rate,
        vibrato_extent_cents=gt_extent,
    )
    reports = analyze_expressive_pitch(frames)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    rep = reports[0]
    center_err = abs(rep.steady_center_cents - gt_offset)
    rate_err = abs((rep.vibrato_rate_hz or 0.0) - gt_rate) if rep.vibrato_detected else None
    return {
        "track": "expressive_pitch",
        "engine": "ViolinSense-Pitch (CPU)",
        "vibrato_detected": rep.vibrato_detected,
        "steady_center_cents": rep.steady_center_cents,
        "ground_truth_center_cents": gt_offset,
        "center_abs_error_cents": round(center_err, 2),
        "detected_vibrato_rate_hz": rep.vibrato_rate_hz,
        "ground_truth_rate_hz": gt_rate,
        "rate_abs_error_hz": round(rate_err, 2) if rate_err is not None else None,
        "classification": rep.classification,
        "runtime_ms": round(elapsed_ms, 2),
    }


def benchmark_guitar_fingering() -> dict[str, Any]:
    phrase = build_guitar_arpeggio_phrase()
    t0 = time.perf_counter()
    dp_res = optimize_guitar_fingering(phrase)
    dp_ms = (time.perf_counter() - t0) * 1000.0

    t1 = time.perf_counter()
    greedy_res = greedy_guitar_fingering(phrase)
    greedy_ms = (time.perf_counter() - t1) * 1000.0

    cost_reduction_pct = (
        round(((greedy_res.total_cost - dp_res.total_cost) / greedy_res.total_cost) * 100.0, 2)
        if greedy_res.total_cost > 0
        else 0.0
    )
    return {
        "track": "playability_arrangement",
        "engine": "ViolinSense-Fingering (Viterbi DP vs Greedy)",
        "phrase_notes": len(phrase),
        "dp_total_cost": round(dp_res.total_cost, 2),
        "greedy_total_cost": round(greedy_res.total_cost, 2),
        "cost_reduction_pct": cost_reduction_pct,
        "dp_hand_shift": dp_res.total_hand_shift,
        "greedy_hand_shift": greedy_res.total_hand_shift,
        "dp_runtime_ms": round(dp_ms, 2),
        "greedy_runtime_ms": round(greedy_ms, 2),
    }


def benchmark_online_alignment() -> dict[str, Any]:
    scenarios = ["clean", "pause", "wrong_note", "tempo_drift"]
    per_scenario: dict[str, Any] = {}
    for sc in scenarios:
        targets, obs = build_alignment_scenario(sc)
        follower = CausalScoreFollower(targets, nominal_bpm=100.0)
        t0 = time.perf_counter()
        exact_or_near = 0
        voiced_steps = 0
        final_idx = 0
        for ev in obs:
            step = follower.step(obs_time_sec=ev["time_sec"], obs_midi=ev["midi"])
            final_idx = step.score_index
            if ev["midi"] is not None:
                voiced_steps += 1
                if abs(step.score_index - ev["expected_idx"]) <= 1:
                    exact_or_near += 1
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        acc = round((exact_or_near / max(1, voiced_steps)) * 100.0, 1)
        per_scenario[sc] = {
            "within_1_note_acc_pct": acc,
            "final_score_index": final_idx,
            "target_end_index": len(targets) - 1,
            "avg_step_ms": round(elapsed_ms / max(1, len(obs)), 3),
        }
    return {
        "track": "online_alignment",
        "engine": "ViolinSense-Align (Causal Online Follower)",
        "scenarios": per_scenario,
    }


def run_all_benchmarks() -> dict[str, Any]:
    return {
        "suite": "ViolinSense-Bench v0.1",
        "execution_mode": "deterministic_cpu",
        "results": [
            benchmark_expressive_pitch(),
            benchmark_guitar_fingering(),
            benchmark_online_alignment(),
        ],
    }


if __name__ == "__main__":
    print(json.dumps(run_all_benchmarks(), indent=2))
