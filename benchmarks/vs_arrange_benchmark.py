"""VS-Arrange benchmark: multi-objective solver comparison, ablations, Pareto (R5).

EN: Controlled, reproducible experiment for engines/arrange/multi_objective.py.

    Pieces (6): the existing ensemble_demo_piece.json plus 5 ORIGINAL CC0-style
    fixtures (backend/tests/fixtures/vs_arrange_*.json) covering folk melody,
    hymn chorale (4-voice), arpeggio study, romantic leaps, two-voice
    invention. The chorale is additionally arranged MERGED (all 16 notes as
    interleaved chord groups) to exercise group hard constraints.

    Solvers compared on a SHARED explicit metric core (melody fidelity,
    harmony/register-role fidelity, pitch & rhythm ratios, rank-matched
    continuity in semitones, voice crossings), each solver's own honest
    violation/unplayable count, its cost semantics, and wall time:
      - baselines (V1.0 H): greedy, dp, beam (arranger.py, single-objective
        fingering cost; their `total_cost` is reported as `solver_cost` with
        baseline semantics, clearly separated from the multi-objective numbers);
      - multi-objective (R5): group_beam, local_search, anneal (weights =
        balanced profile; full objective incl. difficulty term reported).

    Ablations (>= 3): zero w_smooth (no continuity), zero w_fingering (no
    fingering cost), zero w_difficulty (no difficulty objective) vs the full
    balanced weights, solver=local_search, identical inputs and seeds.

    Pareto: per piece/part/target, arrange_pareto() yields the three direction
    candidates; we record pairwise distinctness and non-dominance. NO single
    optimum is claimed anywhere.

    Output discipline (task contract):
      - full results go to a PRIVATE job dir:
        VIOLINSENSE_BENCH_OUT > SLURM_JOB_ID > mkdtemp;
      - small summary JSONs (no audio, no logs) are archived into
        benchmarks/results/vs_arrange/ bound to git SHA + JobID;
      - archived summaries contain NO wall-clock timestamps so identical
        code+inputs produce diff-stable files (job id fields除外).

    Honesty: the difficulty score is a HEURISTIC (key name carries the label);
    it is never validated by professional players inside this benchmark.

ZH: engines/arrange/multi_objective.py 的可复现对照实验。
    曲目(6): 既有 ensemble_demo_piece.json + 5 个原创 CC0 风格 fixture(民歌
    旋律/圣咏四声部/琶音练习/浪漫大跳/二声部创意曲); 圣咏额外做 MERGED 变体
    (16 音合并为交错和弦组)以压实组级硬约束。
    求解器对照(共享显式指标核心 + 各自诚实违规数 + 各自代价语义 + 耗时):
      - 基线(V1.0 H): greedy/dp/beam(单目标指法代价, 其 total_cost 以
        solver_cost 字段如实区分上报);
      - 多目标(R5): group_beam/local_search/anneal(balanced 权重, 全目标)。
    消融(>=3): 置零 w_smooth / w_fingering / w_difficulty 对比全权重
    (local_search, 同输入同种子)。
    Pareto: 每曲目×声部×目标乐器输出三方向候选, 记录两两差异度与非支配性,
    全程不宣称单一最优。
    输出纪律: 全量结果进作业私有目录(VIOLINSENSE_BENCH_OUT > SLURM_JOB_ID >
    mkdtemp); 小 JSON 摘要归档 benchmarks/results/vs_arrange/, 绑定 git SHA +
    JobID; 归档摘要不含时间戳(同代码同输入可 diff, JobID 字段除外)。
    诚实性: 难度分为启发式估计(键名自带 heuristic 标签), 本基准内从未经
    专业演奏者验证。

    Reproduce / 复现:
        sbatch scripts/vs_arrange.sbatch
        python benchmarks/vs_arrange_benchmark.py   # 直接等价入口
"""
from __future__ import annotations

import getpass
import json
import os
import shutil
import sys
import tempfile
import time

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engines.arrange import arranger  # noqa: E402
from engines.arrange.multi_objective import (  # noqa: E402
    ENGINE_ID as MO_ENGINE_ID,
    SOLVERS,
    ArrangeWeights,
    arrange_multi_objective,
    arrange_pareto,
)
from engines.arrange.instruments import FROZEN_WEIGHTS  # noqa: E402

TARGETS = ("violin", "piano", "guitar")
BASELINE_METHODS = ("greedy", "dp", "beam")
FIXTURE_DIR = os.path.join(REPO_ROOT, "backend", "tests", "fixtures")
PIECE_FILES = (
    "ensemble_demo_piece.json",
    "vs_arrange_folk_song.json",
    "vs_arrange_hymn_chorale.json",
    "vs_arrange_arpeggio_study.json",
    "vs_arrange_romantic_leaps.json",
    "vs_arrange_invention_two_voice.json",
)
# 消融项(>=3; 与 ArrangeWeights.with_ablations 的合法键一致)
# / Ablation terms (>= 3; keys legal for ArrangeWeights.with_ablations).
ABLATIONS = (
    ("full", ()),
    ("no_continuity", ("w_smooth",)),
    ("no_fingering_cost", ("w_fingering",)),
    ("no_difficulty_objective", ("w_difficulty",)),
)
RESULTS_DIR = os.path.join(REPO_ROOT, "benchmarks", "results", "vs_arrange")
LEAP_SEMITONES = 7


# ---------------------------------------------------------------------------
# 输入装载 / Input loading
# ---------------------------------------------------------------------------
def load_pieces() -> list[dict]:
    """装载 6 个曲目 + 圣咏 MERGED 变体 / Load the 6 pieces (+ chorale MERGED variant)."""
    pieces: list[dict] = []
    for fname in PIECE_FILES:
        with open(os.path.join(FIXTURE_DIR, fname), "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        for part in raw["parts"]:
            pieces.append({
                "piece": raw["title"],
                "file": fname,
                "part": part["part_id"],
                "variant": "flat",
                "notes": [dict(e) for e in part["events"]],
            })
    # 圣咏 MERGED: 四声部合并成交错和弦组(同拍 4 音) / chorale MERGED:
    # all four voices merged into interleaved 4-note chord groups.
    with open(os.path.join(FIXTURE_DIR, "vs_arrange_hymn_chorale.json"), "r", encoding="utf-8") as fh:
        chorale = json.load(fh)
    merged = [dict(e) for part in chorale["parts"] for e in part["events"]]
    pieces.append({"piece": chorale["title"], "file": "vs_arrange_hymn_chorale.json",
                   "part": "merged", "variant": "merged", "notes": merged})
    return pieces


# ---------------------------------------------------------------------------
# 共享显式指标核心(只依赖 midi 值, 六个求解器通用)
# / Shared explicit metric core (midi-values only; identical for all solvers)
# ---------------------------------------------------------------------------
def _groups(notes: list[dict]) -> list[list[int]]:
    """按 onset 相等切连续组 / Contiguous equal-onset groups."""
    out: list[list[int]] = []
    start = 0
    for i in range(1, len(notes) + 1):
        if i == len(notes) or notes[i]["onset_beats"] != notes[start]["onset_beats"]:
            out.append(list(range(start, i)))
            start = i
    return out


def metrics_core(original: list[dict], arranged: list[dict]) -> dict:
    """显式指标核心(定义与 multi_objective.compute_metrics 一致, 但只依赖
    midi/onset/dur, 可对任何遵守契约的求解器输出计算):
      - melody_fidelity: 每组原 midi 最高的音保持原音高的比例;
      - harmony_fidelity: 音级多重集相等 且 原低音仍最低、原高音仍最高的组比例;
      - pitch_ratio / rhythm_ratio: 音高/节奏逐音保持比例;
      - continuity_semitones: 相邻组同声部行 |Δmidi| 均值;
      - voice_crossings: 组内原序被颠倒的音对数。
    / Explicit metric core (same definitions as multi_objective.compute_metrics
    but dependent only on midi/onset/dur, so any contract-abiding solver output
    can be scored identically)."""
    groups = _groups(arranged)
    melody_total = melody_kept = 0
    role_ok = 0
    crossings = 0
    for g in groups:
        # g 是 arranged(规范序)的下标; 原谱音高须经 input_index 回链
        # / g indexes the canonical-order arranged list; original pitches must
        #   be reached via input_index.
        orig = [original[arranged[i]["input_index"]]["midi"] for i in g]
        arr = [arranged[i]["midi_arranged"] for i in g]
        top = max(orig)
        for j, om in enumerate(orig):
            if om == top:
                melody_total += 1
                if arr[j] == om:
                    melody_kept += 1
        if sorted(m % 12 for m in orig) == sorted(a % 12 for a in arr):
            bi = min(range(len(orig)), key=lambda j: (orig[j], j))
            si = max(range(len(orig)), key=lambda j: (orig[j], j))
            if arr[bi] == min(arr) and arr[si] == max(arr):
                role_ok += 1
        for a in range(len(g)):
            for b in range(a + 1, len(g)):
                if orig[a] < orig[b] and arr[a] > arr[b]:
                    crossings += 1

    smooth = moves = 0
    pitch_ok = rhythm_ok = 0
    for i, n in enumerate(arranged):
        src = original[n.get("input_index", i)] if n.get("input_index", i) < len(original) else original[i]
        if n["midi_arranged"] == src["midi"]:
            pitch_ok += 1
        if n["onset_beats"] == src["onset_beats"] and n["dur_beats"] == src["dur_beats"]:
            rhythm_ok += 1
    for g0, g1 in zip(groups, groups[1:]):
        la = g0[-1] - g0[0] + 1
        for r in range(len(g1)):
            smooth += abs(arranged[g1[r]]["midi_arranged"]
                          - arranged[g0[min(r, la - 1)]]["midi_arranged"])
            moves += 1
    n = len(arranged)
    return {
        "melody_fidelity": round(melody_kept / melody_total, 6) if melody_total else 1.0,
        "harmony_fidelity": round(role_ok / len(groups), 6) if groups else 1.0,
        "pitch_ratio": round(pitch_ok / n, 6) if n else 1.0,
        "rhythm_ratio": round(rhythm_ok / n, 6) if n else 1.0,
        "continuity_semitones": round(smooth / moves, 6) if moves else 0.0,
        "voice_crossings": crossings,
    }


# ---------------------------------------------------------------------------
# 单曲×声部×目标×求解器 运行 / One piece×part×target×solver run
# ---------------------------------------------------------------------------
def run_solver(notes: list[dict], target: str, solver: str) -> dict:
    """统一运行并收集指标(基线与多目标同表) / Run one solver and collect a
    unified metric row (baselines and multi-objective in the same table)."""
    t0 = time.perf_counter()
    if solver in BASELINE_METHODS:
        res = arranger.arrange_notes(notes, target, solver, 4)
        elapsed = (time.perf_counter() - t0) * 1000.0
        arranged = [{"input_index": n["input_index"], "midi_arranged": n["midi_arranged"],
                     "onset_beats": n["onset_beats"], "dur_beats": n["dur_beats"]}
                    for n in res.notes]
        row = metrics_core(notes, arranged)
        row.update({
            "solver": solver, "family": "baseline_v1h",
            "violations_unplayable": res.n_unplayable,  # 基线的诚实违规数(含组审计)
            "n_unplayable": res.n_unplayable,
            "solver_cost": round(res.total_cost, 6),    # 基线代价语义(单目标指法)
            "time_ms": round(elapsed, 3),
        })
        return row
    res = arrange_multi_objective(notes, target, solver=solver, profile="balanced")
    elapsed = (time.perf_counter() - t0) * 1000.0
    row = dict(res.metrics)
    row.pop("difficulty_score_heuristic", None)
    row.update({
        "solver": solver, "family": "multi_objective_r5",
        "difficulty_score_heuristic": res.metrics["difficulty_score_heuristic"],
        "violations_unplayable": res.n_violations,
        "n_unplayable": sum(1 for n in res.notes if n["unplayable"]),
        "solver_cost": round(res.total_objective, 6),   # 多目标全目标语义
        "time_ms": round(elapsed, 3),
    })
    return row


def run_ablation(notes: list[dict], target: str) -> list[dict]:
    """消融对比(full + 3 个置零项; local_search, 同输入) / Ablation rows
    (full + the three zeroed weights; local_search; identical inputs)."""
    rows = []
    for name, disabled in ABLATIONS:
        w = ArrangeWeights().with_ablations(disabled)
        res = arrange_multi_objective(notes, target, solver="local_search", weights=w)
        rows.append({
            "ablation": name,
            "disabled": list(disabled),
            "total_objective": round(res.total_objective, 6),
            "difficulty_score_heuristic": res.metrics["difficulty_score_heuristic"],
            "melody_fidelity": res.metrics["melody_fidelity"],
            "harmony_fidelity": res.metrics["harmony_fidelity"],
            "continuity_semitones": res.metrics["continuity_semitones"],
            "voice_crossings": res.metrics["voice_crossings"],
            "playability_cost": res.metrics["playability_cost"],
            "n_violations": res.n_violations,
        })
    return rows


def git_sha() -> str:
    """当前提交(仅记录, 不派生子进程失败) / Current commit (recorded best-effort)."""
    try:
        import subprocess
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT,
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


# ---------------------------------------------------------------------------
# 主流程 / Main
# ---------------------------------------------------------------------------
def main() -> int:
    out_dir = os.environ.get("VIOLINSENSE_BENCH_OUT") \
        or (os.path.join(tempfile.gettempdir(), f"vs_arrange_{os.environ.get('SLURM_JOB_ID', 'local')}")
            if os.environ.get("SLURM_JOB_ID") else tempfile.mkdtemp(prefix="vs_arrange_"))
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(RESULTS_DIR, exist_ok=True)
    job_id = os.environ.get("SLURM_JOB_ID", "local")
    sha = git_sha()
    print(f"[vs_arrange] out_dir={out_dir} job={job_id} sha={sha[:12]}")

    pieces = load_pieces()
    n_runs = 0

    # ---- 1) 求解器对照 / solver comparison ----
    comparison: list[dict] = []
    for p in pieces:
        for target in TARGETS:
            for solver in BASELINE_METHODS + tuple(SOLVERS):
                row = run_solver(p["notes"], target, solver)
                row.update({"piece_file": p["file"], "part": p["part"],
                            "variant": p["variant"], "target": target})
                comparison.append(row)
                n_runs += 1
        print(f"[vs_arrange] compared {p['file']}:{p['part']} (cum runs={n_runs})")

    # ---- 2) 消融 / ablations ----
    ablations: list[dict] = []
    for p in pieces:
        for target in TARGETS:
            rows = run_ablation(p["notes"], target)
            for r in rows:
                r.update({"piece_file": p["file"], "part": p["part"], "target": target})
            ablations.extend(rows)
            n_runs += len(rows)
        print(f"[vs_arrange] ablated {p['file']}:{p['part']} (cum runs={n_runs})")

    # ---- 3) Pareto / Pareto candidates ----
    pareto: list[dict] = []
    for p in pieces:
        for target in TARGETS:
            pr = arrange_pareto(p["notes"], target, difficulty_level=3.0).to_dict()
            pareto.append({"piece_file": p["file"], "part": p["part"], "variant": p["variant"],
                           "target": target,
                           "distinctness": pr["distinctness"],
                           "nondominated": pr["nondominated"],
                           "candidates": [
                               {"profile": c["profile"],
                                "metrics": c["metrics"],
                                "n_violations": c["n_violations"],
                                "total_objective": c["total_objective"],
                                "time_ms": c["solve_time_ms"]}
                               for c in pr["candidates"]]})
            n_runs += 1
        print(f"[vs_arrange] pareto {p['file']}:{p['part']} (cum runs={n_runs})")

    full = {
        "engine": MO_ENGINE_ID,
        "frozen_weights_instruments": FROZEN_WEIGHTS,
        "git_sha": sha,
        "slurm_job_id": job_id,
        "n_pieces": len(pieces),
        "n_runs": n_runs,
        "solver_comparison": comparison,
        "ablations": ablations,
        "pareto": pareto,
        "honesty_note": "difficulty_score_heuristic 为启发式估计, 未经专业演奏者验证 "
                        "(difficulty is a heuristic estimate, never player-validated)",
    }
    full_path = os.path.join(out_dir, "vs_arrange_full_results.json")
    with open(full_path, "w", encoding="utf-8") as fh:
        json.dump(full, fh, ensure_ascii=False, indent=1)
    print(f"[vs_arrange] full results -> {full_path}")

    # ---- 4) 小摘要归档(绑定 SHA+JobID; 无时间戳) / small archived summaries ----
    def _agg(rows: list[dict], key: str) -> dict:
        out: dict[str, dict] = {}
        for r in rows:
            bucket = out.setdefault(r[key], {"n": 0})
            bucket["n"] += 1
            for k, v in r.items():
                if isinstance(v, (int, float)) and k not in ("n",):
                    bucket[k] = round(bucket.get(k, 0.0) + v, 6)
        for bucket in out.values():
            n = bucket.pop("n")
            for k in list(bucket):
                if k != "n":
                    bucket[k] = round(bucket[k] / n, 6)
            bucket["n_runs"] = n
        return out

    summary = {
        "engine": MO_ENGINE_ID,
        "git_sha": sha,
        "slurm_job_id": job_id,
        "n_pieces": len(pieces),
        "n_runs_total": n_runs,
        "solver_comparison_aggregate_by_solver": _agg(comparison, "solver"),
        "ablation_aggregate_by_ablation": _agg(ablations, "ablation"),
        "pareto_distinctness_mean": {
            pair: round(float(np.mean([p["distinctness"][pair] for p in pareto
                                       if pair in p["distinctness"]])), 6)
            for pair in ("melody|playability", "melody|difficulty", "playability|difficulty")},
        "pareto_all_candidates_distinct_rate": round(
            float(np.mean([all(v > 0 for v in p["distinctness"].values()) for p in pareto])), 6),
        "pareto_nondominated_rate": {
            d: round(float(np.mean([p["nondominated"][d] for p in pareto])), 6)
            for d in ("melody", "playability", "difficulty")},
        "honesty_note": full["honesty_note"],
    }
    with open(os.path.join(RESULTS_DIR, "vs_arrange_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(RESULTS_DIR, "vs_arrange_ablations.json"), "w", encoding="utf-8") as fh:
        json.dump({"engine": MO_ENGINE_ID, "git_sha": sha, "slurm_job_id": job_id,
                   "ablations": ablations}, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(RESULTS_DIR, "vs_arrange_pareto.json"), "w", encoding="utf-8") as fh:
        json.dump({"engine": MO_ENGINE_ID, "git_sha": sha, "slurm_job_id": job_id,
                   "pareto": pareto}, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"git_sha": sha, "slurm_job_id": job_id, "user": getpass.getuser(),
                   "n_runs": n_runs, "archived": ["vs_arrange_summary.json",
                                                  "vs_arrange_ablations.json",
                                                  "vs_arrange_pareto.json"]}, fh, indent=1)
    print(f"[vs_arrange] archived summaries -> {RESULTS_DIR}")
    print(f"[vs_arrange] DONE runs={n_runs}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
