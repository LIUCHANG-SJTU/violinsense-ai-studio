"""ViolinSense-Align 对照基准(V0.5-B 首批)。

三跟随器 × 九场景 × 三种子, 全部逐事件因果驱动:
  V04_greedy  — V0.4 单候选贪心(缺陷基线)
  V2_beam     — 多假设束搜索(本轮交付)
  online_dtw  — 朴素在线 DTW 对照

场景: 正常 / 渐快 / 渐慢 / 速度突变 / 错音 / 漏音 / 长停顿 / 重奏 / 跳跃。
真值: 事件生成时直接记录 (event → true_score_idx | None=错音不可归因)。
因果性: 跟随器逐事件驱动, 不使用未来观测。

诚实边界:
  - 合成受控信号; 旋律全唯一音高(重复旋律歧义 = V2 v1 已知限制, 另列)
  - Matchmaker HMM 需 MIDI 文件适配器, 本轮未接入 — 如实缺省, 不伪造成绩
  - V2 confidence 为束内相对度量, 未经校准
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from engines.score_following.align_v2 import BeamSearchFollower  # noqa: E402
from engines.score_following.online_align import (  # noqa: E402
    CausalScoreFollower,
    ScoreTarget,
)

OUT = REPO / "benchmarks/results/align_benchmark"
OUT.mkdir(parents=True, exist_ok=True)

N_NOTES = 16
STEP = 2          # 上行全音阶(唯一音高 — 重复旋律歧义是 V2 v1 已知限制)
NOMINAL = 0.625    # 名义每音秒数


def make_score() -> list[ScoreTarget]:
    return [ScoreTarget(f"t{i}", 60 + i * STEP, float(i), 1.0) for i in range(N_NOTES)]


# ---------------------------------------------------------------------------
# 场景生成
#   返回 (events[(t, midi)], truth[event→true_idx|None], tempo_truth[event])
#   tempo_truth = 名义 0.625s/事件下的真实相对速度(加速=1.33 等)
# ---------------------------------------------------------------------------

def sc_normal(seed):
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    for i in range(N_NOTES):
        t += NOMINAL + rng.uniform(-0.02, 0.02)
        ev.append((t, 60 + i * STEP))
        truth.append(i)
        tempo.append(1.0)
    return ev, truth, tempo


def sc_accel(seed):
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    for i in range(N_NOTES):
        dur = 0.78 - (0.78 - 0.47) * i / (N_NOTES - 1)
        t += dur + rng.uniform(-0.01, 0.01)
        ev.append((t, 60 + i * STEP))
        truth.append(i)
        tempo.append(round(NOMINAL / dur, 3))
    return ev, truth, tempo


def sc_ritard(seed):
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    for i in range(N_NOTES):
        dur = 0.47 + (0.78 - 0.47) * i / (N_NOTES - 1)
        t += dur + rng.uniform(-0.01, 0.01)
        ev.append((t, 60 + i * STEP))
        truth.append(i)
        tempo.append(round(NOMINAL / dur, 3))
    return ev, truth, tempo


def sc_abrupt(seed):
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    for i in range(N_NOTES):
        dur = 0.625 if i < 8 else 0.4
        t += dur + rng.uniform(-0.01, 0.01)
        ev.append((t, 60 + i * STEP))
        truth.append(i)
        tempo.append(round(NOMINAL / dur, 3))
    return ev, truth, tempo


def sc_wrong(seed):
    rng = np.random.default_rng(seed)
    wrong = set(rng.choice(N_NOTES, size=2, replace=False))
    ev, truth, tempo, t = [], [], [], 0.1
    for i in range(N_NOTES):
        pitch = 60 + i * STEP + (2 if i in wrong else 0)
        t += NOMINAL
        ev.append((t, pitch))
        truth.append(None if i in wrong else i)
        tempo.append(1.0)
    return ev, truth, tempo


def sc_missing(seed):
    rng = np.random.default_rng(seed)
    miss = set(rng.choice(N_NOTES, size=2, replace=False))
    ev, truth, tempo, t = [], [], [], 0.1
    for i in range(N_NOTES):
        t += NOMINAL
        if i in miss:
            continue                      # 漏音: 无观测
        ev.append((t, 60 + i * STEP))
        truth.append(i)
        tempo.append(1.0)
    return ev, truth, tempo


def sc_pause(seed):
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    for i in range(N_NOTES):
        t += NOMINAL
        ev.append((t, 60 + i * STEP))
        truth.append(i)
        tempo.append(1.0)
        if i == 7:
            t += 2.2                      # 长停顿
    return ev, truth, tempo


def sc_repeat(seed):
    """重奏: 演奏 0-3 → 重放 4-7 → 继续 8-15; 回放真值 = 原 idx。"""
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    order = [(i, i) for i in range(4)] + [(4 + j, j) for j in range(4, 8)] \
        + [(8 + k, k) for k in range(8, N_NOTES)]
    for score_i, _ in order:
        t += NOMINAL
        ev.append((t, 60 + score_i * STEP))
        truth.append(score_i)
        tempo.append(1.0)
    return ev, truth, tempo


def sc_jump(seed):
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    for i in list(range(4)) + list(range(10, N_NOTES)):
        t += NOMINAL
        ev.append((t, 60 + i * STEP))
        truth.append(i)
        tempo.append(1.0)
    return ev, truth, tempo


SCENARIOS = {
    "normal": sc_normal,
    "accel": sc_accel,
    "ritard": sc_ritard,
    "abrupt_tempo": sc_abrupt,
    "wrong_notes": sc_wrong,
    "missing": sc_missing,
    "long_pause": sc_pause,
    "repeat": sc_repeat,
    "jump": sc_jump,
}


# ---------------------------------------------------------------------------
# 跟随器注册
# ---------------------------------------------------------------------------

def make_v04(targets):
    return CausalScoreFollower(targets)


def make_v2(targets):
    return BeamSearchFollower(targets)


class OnlineDTW:
    """朴素在线 DTW: 逐观测扩展一列, 位置 = 当前列 argmin(因果)。"""

    def __init__(self, score_pitches: list[int]) -> None:
        self.score = score_pitches
        self.col = np.full(len(score_pitches), np.inf)
        self.col[0] = 0.0
        self.pos = 0

    def step(self, _t: float, midi: int | None) -> ScoreTarget:
        if midi is not None:
            new = np.empty(len(self.score))
            for i, sp in enumerate(self.score):
                cost = 0.0 if sp == midi else 1.0 + min(abs(sp - midi), 6) * 0.25
                best_prev = self.col[i]
                if i > 0:
                    best_prev = min(best_prev, self.col[i - 1])
                if i + 1 < len(self.col):
                    best_prev = min(best_prev, self.col[i + 1])
                new[i] = best_prev + cost
            self.col = new
        self.pos = int(np.argmin(self.col))
        return ScoreTarget(f"d{self.pos}", self.score[self.pos], float(self.pos), 1.0)


def make_dtw(targets):
    return OnlineDTW([t.midi for t in targets])


FOLLOWERS = {
    "V04_greedy": make_v04,
    "V2_beam": make_v2,
    "online_dtw": make_dtw,
}


# ---------------------------------------------------------------------------
# 单次运行 + 指标
# ---------------------------------------------------------------------------

def run_one(follower, events, truth, tempo_truth):
    errors: list[float] = []
    latencies: list[float] = []
    tempo_errs: list[float] = []
    fp_jumps = 0
    prev_pos = 0
    for k, (t_sec, midi) in enumerate(events):
        t0 = time.perf_counter()
        step = follower.step(t_sec, midi)
        latencies.append((time.perf_counter() - t0) * 1000)
        true_idx = truth[k]
        if true_idx is None:
            continue                   # 错音不可归因 — 不参与位置误差
        est = getattr(step, "estimated_beats", None) or step.score_beats
        errors.append(abs(est - float(true_idx)))
        if len(tempo_truth) > k:
            tempo_errs.append(abs(step.tempo_ratio - tempo_truth[k]))
        if abs(step.score_index - prev_pos) > 2 and abs(true_idx - prev_pos) <= 1:
            fp_jumps += 1              # 真值无跳转却发生大跳 → 错误跳转
        prev_pos = step.score_index
    return {
        "beat_mae": round(float(np.mean(errors)), 3) if errors else None,
        "median_err": round(float(np.median(errors)), 3) if errors else None,
        "acc_0.1": round(float(np.mean([e <= 0.1 for e in errors])), 3) if errors else None,
        "acc_0.3": round(float(np.mean([e <= 0.3 for e in errors])), 3) if errors else None,
        "acc_0.5": round(float(np.mean([e <= 0.5 for e in errors])), 3) if errors else None,
        "tempo_mae": round(float(np.mean(tempo_errs)), 3) if tempo_errs else None,
        "false_jumps": fp_jumps,
        "p50_latency_ms": round(float(np.percentile(latencies, 50)), 3),
        "p95_latency_ms": round(float(np.percentile(latencies, 95)), 3),
    }


def main() -> int:
    score = make_score()
    rows: list[dict] = []

    for seed in (1, 2, 3):
        for scen_name, gen in SCENARIOS.items():
            events, truth, tempo_truth = gen(seed)
            for fname, factory in FOLLOWERS.items():
                follower = factory(score)
                latencies: list[float] = []
                errs, fpj = [], 0
                prev = 0
                tempo_errs = []
                for k, (t_sec, midi) in enumerate(events):
                    t0 = time.perf_counter()
                    s = follower.step(t_sec, midi)
                    latencies.append((time.perf_counter() - t0) * 1000)
                    ti = truth[k]
                    # 统一位置读取: V0.4/V2 有 score_beats, OnlineDTW 返回
                    # ScoreTarget(onset_beats) — 回退链兼容三跟随器
                    est = (getattr(s, "estimated_beats", None)
                           or getattr(s, "score_beats", None)
                           or getattr(s, "onset_beats", 0.0))
                    if ti is None:
                        continue
                    errs.append(abs(est - float(ti)))
                    # OnlineDTW 的 ScoreTarget 无 tempo_ratio — 缺失不进
                    # tempo MAE 统计(如实缺省)
                    tr = getattr(s, "tempo_ratio", None)
                    if tr is not None:
                        tempo_errs.append(abs(tr - tempo_truth[k]))
                    # score_index 归一: V0.4/V2 有该属性; OnlineDTW 用
                    # onset_beats(int(pos)) 回退
                    s_idx = getattr(s, "score_index", None)
                    if s_idx is None:
                        s_idx = int(getattr(s, "onset_beats", 0))
                    if abs(s_idx - prev) > 2 and abs(ti - prev) <= 1:
                        fpj += 1
                    prev = s_idx
                rows.append({
                    "follower": fname, "scenario": scen_name, "seed": seed,
                    "beat_mae": round(float(np.mean(errs)), 3) if errs else None,
                    "tempo_mae": round(float(np.mean(tempo_errs)), 3) if tempo_errs else None,
                    "false_jumps": fpj,
                    "p50_latency_ms": round(float(np.percentile(latencies, 50)), 3),
                    "n_events": len(events),
                })

    # 聚合(每个 follower × scenario 对 3 个 seed 求 mean)
    agg: dict[tuple[str, str], dict[str, float]] = {}
    for r in rows:
        key = (r["follower"], r["scenario"])
        slot = agg.setdefault(key, {"beat_mae": [], "tempo_mae": [], "false_jumps": []})
        for metric in ("beat_mae", "tempo_mae", "false_jumps"):
            if r.get(metric) is not None:
                slot[metric].append(r[metric])

    print("\n==== BEAT MAE (mean over 3 seeds) ====")
    header = f"{'scenario':16}" + "".join(f"{f:>14}" for f in FOLLOWERS)
    print(header)
    summary: dict[str, dict] = {}
    for scen in SCENARIOS:
        line = f"{scen:16}"
        for fname in FOLLOWERS:
            vals = agg[(fname, scen)]["beat_mae"]
            mean_v = sum(vals) / len(vals) if vals else float("nan")
            summary[f"{fname}/{scen}"] = mean_v
            line += f"{mean_v:>14.3f}"
        print(line)

    print("\n==== TEMPO MAE (accel/ritard/abrupt — 速度自适应能力) ====")
    for scen in ("accel", "ritard", "abrupt_tempo"):
        line = f"{scen:16}"
        for fname in FOLLOWERS:
            vals = agg[(fname, scen)]["tempo_mae"]
            mean_v = sum(vals) / len(vals) if vals else float("nan")
            line += f"{mean_v:>14.3f}"
        print(line)

    print("\n==== FALSE JUMPS (sum over 3 seeds) ====")
    for scen in SCENARIOS:
        line = f"{scen:16}"
        for fname in FOLLOWERS:
            vals = agg[(fname, scen)]["false_jumps"]
            line += f"{sum(vals):>14}"
        print(line)

    report = {
        "protocol": "synthetic unique-pitch melodies; 9 scenarios x 3 seeds; "
                    "causal event-driven; no real-performance claim",
        "per_row": rows,
        "summary": {f"{f}/{s}": {m: (sum(v[m]) / len(v[m]) if v[m] else None)
                                 for m in ("beat_mae", "tempo_mae", "false_jumps")}
                    for (f, s), v in agg.items()},
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print("ALIGN_BENCH_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
