"""Arrangement solver baseline comparison: greedy vs dp vs beam (V1.0 workflow H).

EN: Reproducible controlled experiment (task H deliverable): the SAME 20-note
    monophonic sample (DEMO_MELODY below, fixed constants, no RNG) is arranged
    to violin / piano / guitar with all three solver baselines. Results are
    written to benchmarks/results/arrange_baselines.json with NO timestamps —
    the file is byte-stable for identical code+input, so re-runs are diffable.
    Reproduce via:
        sbatch scripts/arrange_h.sbatch        # logged, self-verifying job
        python benchmarks/arrange_baselines.py # direct equivalent
    Expected ordering on this cost model: dp <= beam(approx) and dp <= greedy
    (exact guarantee for monophonic input; greedy's path is a valid DP path).
    beam is NOT guaranteed <= greedy (pruning may lose greedy's choice).

ZH: 可复现对照实验(工作流 H 交付物): 同一段 20 音单声部样例(DEMO_MELODY,
    固定常量、无随机源)分别用三种求解基线编配到 violin / piano / guitar,
    结果写入 benchmarks/results/arrange_baselines.json。文件不含时间戳 —
    同代码同输入字节级稳定, 便于 diff 复验。复现方式:
        sbatch scripts/arrange_h.sbatch        # 落日志的自验作业
        python benchmarks/arrange_baselines.py # 等价的直跑方式
    本代价模型下的预期序: dp <= beam(近似) 且 dp <= greedy(单声部下严格
    成立; greedy 的路径是 DP 图中的合法路径)。beam 不保证 <= greedy
    (剪枝可能丢掉 greedy 的选择)。
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engines.arrange.arranger import ENGINE_ID, arrange_beam, arrange_dp, arrange_greedy  # noqa: E402
from engines.arrange.instruments import FROZEN_WEIGHTS  # noqa: E402

RESULTS_PATH = os.path.join(REPO_ROOT, "benchmarks", "results", "arrange_baselines.json")

# 固定 20 音样例: 上行音阶 + 折返 + 大跳, 覆盖三乐器共同音域
# (violin 55..115 / piano 21..108 / guitar 40..84 — 全部 55..84 区间内, 无移调)
# Fixed 20-note sample: ascending scale + turn + leaps, inside the shared
# compass of all three instruments (no transposition exercised here; the
# transposition path is covered by unit tests).
DEMO_MELODY: list[dict] = [
    {"midi": m, "onset_beats": 0.5 * i, "dur_beats": 0.5}
    for i, m in enumerate([
        72, 74, 76, 77, 79, 81, 83, 84,   # C5..C6 上行 / ascending
        76, 72,                            # 折返 / turn down
        67, 69, 71, 72, 74, 76,            # G4..E5 再攀 / climb again
        67, 64, 60, 55,                    # 大跳回落 G3 / leap down to G3
    ])
]

TARGETS = ("violin", "piano", "guitar")
METHODS = ("greedy", "dp", "beam")


def _run_one(target: str, method: str) -> dict:
    """跑一次"目标乐器 × 方法"并提取摘要字段 / Run one (target, method) cell and extract summary fields."""
    if method == "greedy":
        res = arrange_greedy(DEMO_MELODY, target)
    elif method == "dp":
        res = arrange_dp(DEMO_MELODY, target)
    else:
        res = arrange_beam(DEMO_MELODY, target, beam=4)
    d = res.to_dict()
    return {
        "total_cost": d["total_cost"],
        "avg_cost_per_note": d["avg_cost_per_note"],
        "pitch_ratio": d["fidelity"]["pitch_ratio"],
        "rhythm_ratio": d["fidelity"]["rhythm_ratio"],
        "transposed_count": d["transposed_count"],
        "n_unplayable": d["n_unplayable"],
    }


def main() -> int:
    report: dict = {
        "engine": ENGINE_ID,
        "benchmark_id": "arrange_baselines_v1",
        "reproducible": {
            "script": "benchmarks/arrange_baselines.py",
            "sbatch": "scripts/arrange_h.sbatch",
            "melody_source": "DEMO_MELODY (module constant, 20 notes, no RNG)",
            "deterministic": True,
            "cost_model_weights": FROZEN_WEIGHTS,
            "note": "no timestamps by design — identical code+input yields byte-identical JSON",
        },
        "melody": {
            "sample_type": "synthetic fixed melody (not real-world performance data)",
            # 合成固定样例, 非真实演奏数据(AGENTS.md 规则 2 标注义务)
            # / synthetic fixed sample, not real performance data (AGENTS.md rule 2).
            "n_notes": len(DEMO_MELODY),
            "monophonic": True,
            "midi_min": int(np.min([n["midi"] for n in DEMO_MELODY])),
            "midi_max": int(np.max([n["midi"] for n in DEMO_MELODY])),
            "notes": DEMO_MELODY,
        },
        "results": {},
        "summary": {"dp_vs_greedy_cost_delta": {}, "beam_vs_dp_cost_delta": {}},
    }
    for target in TARGETS:
        per_target: dict[str, dict] = {}
        for method in METHODS:
            per_target[method] = _run_one(target, method)
        report["results"][target] = per_target
        report["summary"]["dp_vs_greedy_cost_delta"][target] = round(
            per_target["dp"]["total_cost"] - per_target["greedy"]["total_cost"], 6)
        report["summary"]["beam_vs_dp_cost_delta"][target] = round(
            per_target["beam"]["total_cost"] - per_target["dp"]["total_cost"], 6)

    os.makedirs(os.path.dirname(RESULTS_PATH), exist_ok=True)
    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    # 控制台摘要(与 JSON 同源) / console summary (same source as the JSON)
    print("ARRANGE_BASELINES", json.dumps({
        "out": os.path.relpath(RESULTS_PATH, REPO_ROOT),
        "dp_vs_greedy_cost_delta": report["summary"]["dp_vs_greedy_cost_delta"],
        "beam_vs_dp_cost_delta": report["summary"]["beam_vs_dp_cost_delta"],
        "n_unplayable": {t: {m: report["results"][t][m]["n_unplayable"] for m in METHODS}
                         for t in TARGETS},
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
