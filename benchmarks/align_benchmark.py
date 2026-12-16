"""ViolinSense-Align 对照基准(V0.5-B 首批)。

三跟随器 × 九场景 × 三种子, 全部逐事件因果驱动:
  V04_greedy  — V0.4 单候选贪心(缺陷基线)
  V2_beam     — 多假设束搜索(本轮交付)
  online_dp   — 朴素在线局部 DP 对照(如实标注: 非全局 DTW 规整)

场景: 正常 / 渐快 / 渐慢 / 速度突变 / 错音 / 漏音 / 长停顿(含显式 None
观测) / 重奏(0-7→回放4-7→8-15) / 跳跃。
真值: 事件生成时直接记录 (event → true_score_idx | None=错音/静默不可归因)。
因果性: 跟随器逐事件驱动, 不使用未来观测。

评价器契约(V1.2, 先于算法运行): 长度一致 / 真值在谱内 / 音高-真值一致 /
时间严格递增 / 起始时间戳从 0 附近开始 — 违反直接失败。

诚实边界:
  - 合成受控信号; 旋律全唯一音高(重复旋律歧义 = V2 v1 已知限制, 另列)
  - Matchmaker HMM 需 MIDI 文件适配器, 本轮未接入 — 如实缺省, 不伪造成绩
  - V2 confidence 为束内相对度量, 未经校准
  - 三种子共享同一乐谱(设计使然: 同一曲目的不同演奏); 种子只改变演奏抖动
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

import os
import tempfile


def _bench_out(sub: str) -> Path:
    """基准输出目录: 作业内 → /tmp/violinsense_bench/<JOBID>/; 手动运行 →
    mkdtemp 独立目录(PI R5 Task 0: 防多次手动运行同写 manual/ 互相覆盖)。
    Benchmark output dir: per-job /tmp path under Slurm; manual runs get an
    isolated mkdtemp dir so concurrent manual runs never overwrite each other."""
    env = os.environ.get("VIOLINSENSE_BENCH_OUT")
    if env:
        return Path(env) / sub
    job = os.environ.get("SLURM_JOB_ID")
    if job:
        return Path("/tmp/violinsense_bench") / job / sub
    return Path(tempfile.mkdtemp(prefix="vs_bench_")) / sub


OUT = _bench_out("align_benchmark")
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
    """长停顿(评审修正): 停顿期间显式注入 None(静默)观测 — 跟随器必须
    真实消费静默事件, 而非仅在时间轴上跳过。None 观测真值=None(不归因)。
    Long pause (review fix): explicit None (silence) observations are
    injected during the pause; truth=None (not attributable)."""
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    for i in range(N_NOTES):
        t += NOMINAL + rng.uniform(-0.02, 0.02)
        ev.append((t, 60 + i * STEP))
        truth.append(i)
        tempo.append(1.0)
        if i == 7:
            pause_start = t
            for k in range(1, 5):          # 4 个显式静默观测(≈0.55s 间隔)
                ev.append((pause_start + k * 0.55, None))
                truth.append(None)
                tempo.append(1.0)
            t = pause_start + 2.2          # 停顿总长 2.2s(> max_tempo_dt_sec)
    return ev, truth, tempo


def sc_repeat(seed):
    """重奏(P0-2 修正): 演奏 0-7 → 回放 4-7 → 继续 8-15。
    回放音的真值 = 原谱索引; 旧实现会生成越界伪位置 [16..23]。
    Repeat (P0-2 fix): play 0-7, replay 4-7, continue 8-15; replayed
    notes map to their original score indices (old GT went out of range)."""
    rng = np.random.default_rng(seed)
    ev, truth, tempo, t = [], [], [], 0.1
    order = list(range(8)) + list(range(4, 8)) + list(range(8, N_NOTES))
    for score_i in order:
        t += NOMINAL + rng.uniform(-0.02, 0.02)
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
# 生成器契约断言(评价器先于算法正确 — 评审 V2.1 要求)
# ---------------------------------------------------------------------------

def validate_scenarios() -> None:
    """契约断言: 长度一致 / 真值在谱内 / 音高-真值一致 / 时间严格递增 /
    起始时间戳从 0 附近开始。任何违反直接抛 AssertionError(评价器不静默)。
    Evaluator contract: lengths agree, truth within score range, pitch
    matches truth, timestamps strictly increasing and starting near 0."""
    for name, gen in SCENARIOS.items():
        for seed in (1, 2, 3):
            ev, truth, tempo = gen(seed)
            assert len(ev) == len(truth) == len(tempo), \
                f"{name}/s{seed}: 长度不一致 {len(ev)}/{len(truth)}/{len(tempo)}"
            for k, ((ts, midi), ti) in enumerate(zip(ev, truth)):
                if ti is not None:
                    assert 0 <= ti < N_NOTES, \
                        f"{name}/s{seed}[{k}]: 真值 {ti} 越界(谱长 {N_NOTES})"
                    assert midi == 60 + ti * STEP, \
                        f"{name}/s{seed}[{k}]: 音高 {midi} 与真值 {ti} 不一致"
                if k:
                    assert ts > ev[k - 1][0], \
                        f"{name}/s{seed}[{k}]: 时间戳非严格递增"
            assert ev[0][0] <= NOMINAL + 0.3, \
                f"{name}/s{seed}: 起始时间戳远离 0 ({ev[0][0]})"
    print("CONTRACT_OK: 9 场景 × 3 种子生成器不变量全部通过")


# ---------------------------------------------------------------------------
# 跟随器注册
# ---------------------------------------------------------------------------

def make_v04(targets):
    return CausalScoreFollower(targets)


def make_v2(targets):
    return BeamSearchFollower(targets)


class OnlineDP:
    """朴素在线局部 DP 对照(如实标注: 非全局 DTW 规整, 仅逐观测扩展一列)。"""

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


def make_dp(targets):
    return OnlineDP([t.midi for t in targets])


FOLLOWERS = {
    "V04_greedy": make_v04,
    "V2_beam": make_v2,
    "online_dp": make_dp,
}


def main() -> int:
    # 评价器契约先于算法运行 — 违反不变量直接失败(V2.1 评审要求)
    validate_scenarios()

    score = make_score()
    rows: list[dict] = []

    for seed in (1, 2, 3):
        for scen_name, gen in SCENARIOS.items():
            events, truth, tempo_truth = gen(seed)
            for fname, factory in FOLLOWERS.items():
                follower = factory(score)
                latencies: list[float] = []
                errs, fpj = [], 0
                prev_pred: int | None = 0
                prev_truth = 0
                tempo_errs = []
                for k, (t_sec, midi) in enumerate(events):
                    t0 = time.perf_counter()
                    s = follower.step(t_sec, midi)
                    latencies.append((time.perf_counter() - t0) * 1000)
                    ti = truth[k]
                    # 统一位置读取: V0.4/V2 有 estimated_beats/score_beats,
                    # OnlineDP 返回 ScoreTarget(onset_beats) — 显式回退链
                    # (0.0 是合法值, 禁止 or 链吞掉)
                    est = getattr(s, "estimated_beats", None)
                    if est is None:
                        est = getattr(s, "score_beats", None)
                    if est is None:
                        est = getattr(s, "onset_beats", 0.0)
                    if ti is None:
                        prev_pred = None      # None 观测后预测增量无定义
                        continue
                    errs.append(abs(est - float(ti)))
                    # OnlineDP 的 ScoreTarget 无 tempo_ratio — 缺失不进
                    # tempo MAE 统计(如实缺省)
                    tr = getattr(s, "tempo_ratio", None)
                    if tr is not None:
                        tempo_errs.append(abs(tr - tempo_truth[k]))
                    # score_index 归一: V0.4/V2 有该属性; OnlineDP 用
                    # onset_beats(int(pos)) 回退
                    s_idx = getattr(s, "score_index", None)
                    if s_idx is None:
                        s_idx = int(getattr(s, "onset_beats", 0))
                    # 错误跳转(评审修正): 比较 预测增量 vs 真值增量,
                    # 而非 预测 vs 上一预测(旧口径在漂移时错误归因)
                    if prev_pred is not None:
                        if (abs(s_idx - prev_pred) > 2
                                and abs(ti - prev_truth) <= 1):
                            fpj += 1
                    prev_pred = s_idx
                    prev_truth = ti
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

    print("\n==== TEMPO MAE (mean over 3 seeds — 全场景, 含 repeat/jump 污染检查) ====")
    for scen in SCENARIOS:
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
                    "causal event-driven; V1.2 evaluator contract enforced "
                    "(repeat GT corrected to 0-7/replay4-7/8-15; pause "
                    "injects explicit None observations); no "
                    "real-performance claim",
        "contract": "PASS",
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
