"""ViolinSense-Align Benchmark V2 — 多曲目统一评测(V0.5-B / Align V2.2 轮)。

相对 V1.2 的扩展(评审 Task 3):
  - 乐面族: 唯一音高 / 重复音符 / 重复旋律 / 同音异节奏(八分 vs 附点) /
    混合音符值含休止 / 不规则节拍(5/8+7/8)
  - 结构事件: 短/长跳跃、单次与多次重奏、停顿、停顿+速度突变组合、
    错音+漏音组合
  - 真值全部使用真实 onset_beats(禁止 score_index 充当位置)
  - 指标: Beat MAE / Median / Acc@0.1/0.3/0.5(beat) / Tempo MAE /
    错误跳转率 / 重定位成功率 / 恢复时间与音符数 / 停顿位置漂移 /
    P50/P95 单步延迟
  - 曲目级 DEV/VAL/TEST 划分(无同曲泄漏); 超参数只允许用 DEV 调
  - 对照臂 7 个实际运行; Matchmaker 官方 HMM: 仓库内无实现/适配器
    (仅 engines/adapters/registry.py 提及)→ 如实标 BLOCKED, 不复用论文成绩

诚实边界:
  - 合成演奏(确定性节拍生成 + 受控扰动), 非真实演奏录音
  - partitura 1.9.1 已就绪, 真实来源乐谱臂留待接入(不在本轮数值内)
  - V2 confidence 未校准; latency 为作业节点 CPU 参考值
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from engines.score_following.align_v2 import (  # noqa: E402
    AlignV2Params,
    BeamSearchFollower,
)
from engines.score_following.align_v22 import AdaptiveRelocFollower  # noqa: E402
from engines.score_following.greedy_v04c import GreedyTempoFixed  # noqa: E402
from engines.score_following.online_align import (  # noqa: E402
    CausalScoreFollower,
    ScoreTarget,
)

OUT = REPO / "benchmarks/results/align_benchmark_v2"
OUT.mkdir(parents=True, exist_ok=True)

BEAT = 60.0 / 96.0      # 名义 96 BPM → 0.625 s/beat
N_SEEDS = 3
MATCHMAKER_STATUS = (
    "BLOCKED: 仓库内无官方 Matchmaker HMM 实现或 MIDI 文件适配器"
    "(仅 engines/adapters/registry.py 提及); 如实缺省, 不复用官方论文成绩"
)

# ---------------------------------------------------------------------------
# 乐面族(beat 基准: (onset_beats, midi, dur_beats), onset 严格递增)
# ---------------------------------------------------------------------------

def p_uniq16():
    return [(float(i), 60 + 2 * i, 1.0) for i in range(16)]


def p_repnote():
    """重复音符: 相邻同音(装饰性重复)。"""
    pitches = [60, 60, 62, 62, 65, 65, 67, 67,
               69, 69, 71, 71, 72, 72, 74, 74]
    return [(float(i), p, 1.0) for i, p in enumerate(pitches)]


def p_repmelody():
    """重复旋律: 4 音动机 ×4 — 同音多解歧义族(V2 重定位的关键考题)。"""
    motif = [60, 62, 64, 65]
    return [(float(i), p, 1.0) for i, p in enumerate(motif * 4)]


def _rhythm_pitches():
    return [60, 62, 64, 65, 67, 69, 71, 72] * 2


def p_rhythm_a():
    """同音序列·节奏 A: 全八分音符(d_beats=0.5)。"""
    return [(i * 0.5, p, 0.5) for i, p in enumerate(_rhythm_pitches())]


def p_rhythm_b():
    """同音序列·节奏 B: 同一音高序列, 附点混合节奏([1, .75, .75, 1.5] 循环)。"""
    cycle = [1.0, 0.75, 0.75, 1.5]
    onsets, t = [], 0.0
    for p in _rhythm_pitches():
        d = cycle[len(onsets) % len(cycle)]
        onsets.append((t, p, d))
        t += d
    return onsets


def p_notevalues():
    """混合音符值 + 休止(间隙): 四分/八分/附点/二分, 休止=onset 间隔。"""
    return [(0.0, 60, 1.0), (1.0, 62, 0.5), (1.5, 64, 1.5),
            (3.0, 65, 0.5), (3.5, 67, 2.0), (6.0, 69, 1.0),
            (7.0, 71, 0.5), (7.5, 72, 1.5), (9.0, 74, 0.5),
            (9.5, 76, 1.0), (10.5, 77, 1.5), (12.0, 79, 2.0),
            (14.0, 81, 0.5), (14.5, 83, 1.0), (15.5, 84, 0.5)]


def p_irregular():
    """不规则节拍: 5/8 + 7/8 交替小节, 八分音符连续网格(无小节间隙)。"""
    pitches = [60, 62, 64, 65, 67, 60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77]
    onsets, bar, k = [], 0, 0
    t = 0.0
    while len(onsets) < len(pitches):
        for _ in range(5 if bar % 2 == 0 else 7):
            if len(onsets) >= len(pitches):
                break
            onsets.append((round(t, 3), pitches[k], 0.5))
            t += 0.5
            k += 1
        bar += 1
    return onsets


PIECES = {
    "uniq16": p_uniq16,
    "repnote": p_repnote,
    "repmelody": p_repmelody,
    "rhythm_a": p_rhythm_a,
    "rhythm_b": p_rhythm_b,
    "notevalues": p_notevalues,
    "irregular": p_irregular,
}

# 曲目级划分 — 同曲不跨划分(无泄漏); 超参数扫描只允许碰 DEV
SPLITS = {
    "DEV": ["uniq16", "repnote"],
    "VAL": ["repmelody", "rhythm_a", "rhythm_b"],
    "TEST": ["notevalues", "irregular"],
}


# ---------------------------------------------------------------------------
# 场景生成: 返回 (events, truth_onsets, tempo_truth, structure)
#   events[k] = (t_sec, midi|None); truth[k] = onset_beats|None(不可归因)
#   structure = {event_idx: 类型}(恢复指标用)
# ---------------------------------------------------------------------------

def _onset_time(dt_beats: float, tempo: float, rng) -> float:
    """演奏时间: beat 差×名义拍长/局部速度 + 小抖动(演奏人性化)。"""
    return dt_beats * BEAT / tempo + float(rng.uniform(-0.02, 0.02))


def sc_normal(notes, rng):
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    for onset, midi, _d in notes:
        t += _onset_time(onset - prev, 1.0, rng)
        prev = onset
        ev.append((t, midi)); tr.append(onset); tp.append(1.0)
    return ev, tr, tp, {}


def sc_accel(notes, rng):
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    n = len(notes)
    for k, (onset, midi, _d) in enumerate(notes):
        tempo = 1.0 + 0.33 * k / (n - 1)
        t += _onset_time(onset - prev, tempo, rng)
        prev = onset
        ev.append((t, midi)); tr.append(onset); tp.append(round(tempo, 3))
    return ev, tr, tp, {}


def sc_ritard(notes, rng):
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    n = len(notes)
    for k, (onset, midi, _d) in enumerate(notes):
        tempo = round(max(1.33 - 0.33 * k / (n - 1), 0.7), 3)
        t += _onset_time(onset - prev, tempo, rng)
        prev = onset
        ev.append((t, midi)); tr.append(onset); tp.append(tempo)
    return ev, tr, tp, {}


def sc_tempo_step(notes, rng):
    """速度突变: 前半 1.0×, 后半 1.5×(96→144)。"""
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    n = len(notes)
    for k, (onset, midi, _d) in enumerate(notes):
        tempo = 1.0 if k < n // 2 else 1.5
        t += _onset_time(onset - prev, tempo, rng)
        prev = onset
        ev.append((t, midi)); tr.append(onset); tp.append(tempo)
    return ev, tr, tp, {}


def sc_wrong(notes, rng):
    wrong = set(rng.choice(len(notes), size=2, replace=False))
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    for k, (onset, midi, _d) in enumerate(notes):
        t += _onset_time(onset - prev, 1.0, rng)
        prev = onset
        ev.append((t, midi + (2 if k in wrong else 0)))
        tr.append(None if k in wrong else onset)
        tp.append(1.0)
    return ev, tr, tp, {}


def sc_missing(notes, rng):
    miss = set(rng.choice(len(notes), size=2, replace=False))
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    for k, (onset, midi, _d) in enumerate(notes):
        t += _onset_time(onset - prev, 1.0, rng)
        prev = onset
        if k in miss:
            continue                      # 漏音: 无观测
        ev.append((t, midi)); tr.append(onset); tp.append(1.0)
    return ev, tr, tp, {}


def sc_pause(notes, rng):
    """停顿: 中段 2.2s 静默(显式 None 观测×4), 恢复事件标记 pause_resume。"""
    ev, tr, tp, structure, t = [], [], [], {}, 0.1
    prev = 0.0
    mid = len(notes) // 2
    for k, (onset, midi, _d) in enumerate(notes):
        t += _onset_time(onset - prev, 1.0, rng)
        prev = onset
        ev.append((t, midi)); tr.append(onset); tp.append(1.0)
        if k == mid - 1:
            pause_start = t
            for j in range(1, 5):
                ev.append((pause_start + j * 0.55, None))
                tr.append(None); tp.append(1.0)
            t = pause_start + 2.2
    structure[mid + 4] = "pause_resume"   # 停顿后首个真实音符事件
    return ev, tr, tp, structure


def _mk_jump(skip: int):
    def _gen(notes, rng):
        n = len(notes)
        # 前奏 n//3(非 n//2)— 跳后须留 ≥5 个事件供 触发+确认+恢复度量
        # (51396167 实证: 前奏 n//2 时跳后仅 2 事件, 重定位机制无法表达)
        keep = list(range(n // 3)) + list(range(n // 3 + skip, n))
        ev, tr, tp, structure, t = [], [], [], {}, 0.1
        for j, k in enumerate(keep):
            onset, midi, dur = notes[k]
            # 结构场景 = 连续演奏语义: 真实时间按音符时值累计 — 跳跃时
            # 演奏者不会等过被跳过的乐谱距离(契约实证: onset 差在跳跃/
            # 回奏处为负或虚大, 时间倒退/伪停顿, 51396133)
            t += _onset_time(dur, 1.0, rng)
            ev.append((t, midi)); tr.append(onset); tp.append(1.0)
            if j == n // 2:             # 跳跃后第一个事件
                structure[j] = "jump"
        return ev, tr, tp, structure
    return _gen


def _mk_repeat(times: int):
    def _gen(notes, rng):
        n = len(notes)
        mid_lo, mid_hi = n // 2 - 2, n // 2 + 2
        order = (list(range(mid_hi)) + list(range(mid_lo, mid_hi)) * times
                 + list(range(mid_hi, n)))
        ev, tr, tp, structure, t = [], [], [], {}, 0.1
        for j, k in enumerate(order):
            onset, midi, dur = notes[k]
            t += _onset_time(dur, 1.0, rng)   # 连续演奏语义(同上)
            ev.append((t, midi)); tr.append(onset); tp.append(1.0)
            if j == mid_hi:             # 第一次回放开始
                structure[j] = "repeat"
        return ev, tr, tp, structure
    return _gen


def sc_combo_pause_tempo(notes, rng):
    """组合: 中段停顿 2.2s, 恢复后立即加速 1.5×(停顿+速度突变)。"""
    ev, tr, tp, structure, t = [], [], [], {}, 0.1
    prev = 0.0
    n = len(notes)
    mid = n // 2
    for k, (onset, midi, _d) in enumerate(notes):
        tempo = 1.0 if k < mid else 1.5
        t += _onset_time(onset - prev, tempo, rng)
        prev = onset
        ev.append((t, midi)); tr.append(onset); tp.append(tempo)
        if k == mid - 1:
            pause_start = t
            for j in range(1, 5):
                ev.append((pause_start + j * 0.55, None))
                tr.append(None); tp.append(tempo)
            t = pause_start + 2.2
    structure[mid + 4] = "pause_resume"
    return ev, tr, tp, structure


def sc_combo_wrong_missing(notes, rng):
    """组合: 错音+漏音交替注入(可归因性独立标注)。"""
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    for k, (onset, midi, _d) in enumerate(notes):
        t += _onset_time(onset - prev, 1.0, rng)
        prev = onset
        if k % 4 == 2:
            continue                      # 漏音: 无观测
        if k % 4 == 1:
            ev.append((t, midi + 2))      # 错音: 不可归因
            tr.append(None)
        else:
            ev.append((t, midi)); tr.append(onset)
        tp.append(1.0)
    return ev, tr, tp, {}


SCENARIOS = {
    "normal": sc_normal,
    "accel": sc_accel,
    "ritard": sc_ritard,
    "tempo_step": sc_tempo_step,
    "wrong": sc_wrong,
    "missing": sc_missing,
    "pause": sc_pause,
    "jump_short": _mk_jump(2),
    "jump_long": _mk_jump(6),
    "repeat": _mk_repeat(1),
    "repeat2": _mk_repeat(2),
    "combo_pause_tempo": sc_combo_pause_tempo,
    "combo_wrong_missing": sc_combo_wrong_missing,
}


# ---------------------------------------------------------------------------
# 对照臂(7 实际运行; Matchmaker HMM = BLOCKED 如实缺省)
# ---------------------------------------------------------------------------

class OnlineDP:
    """朴素在线局部 DP(如实标注: 非全局 DTW 规整)。"""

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
        return ScoreTarget(f"d{self.pos}", self.score[self.pos],
                           float(self.pos), 1.0)


class OnlineDTWStd:
    """标准在线 DTW(对照臂): 逐观测列扩展 + 累计代价, (对角/水平/垂直)步模式。"""

    def __init__(self, score_pitches: list[int]) -> None:
        self.n = len(score_pitches)
        self.score = score_pitches
        self.D = np.full(self.n, np.inf)
        self.D[0] = 0.0

    def step(self, _t: float, midi: int | None) -> ScoreTarget:
        if midi is not None:
            new = np.empty(self.n)
            run = np.inf
            for j, sp in enumerate(self.score):
                c = 0.0 if sp == midi else 1.0 + min(abs(sp - midi), 6) * 0.25
                best = min(self.D[j],
                           self.D[j - 1] if j else np.inf, run)
                run = best + c
                new[j] = run
            self.D = new
        pos = int(np.argmin(self.D))
        return ScoreTarget(f"w{pos}", self.score[pos], float(pos), 1.0)


def make_arms():
    return {
        "V04_greedy": lambda tg: CausalScoreFollower(tg),
        "V04c_greedy_tempofix": lambda tg: GreedyTempoFixed(tg),
        "V21_beam": lambda tg: BeamSearchFollower(tg),
        "V21_tuned_rw4": lambda tg: BeamSearchFollower(
            tg, params=AlignV2Params(resync_after_wrong=4)),
        "V22_adaptive": lambda tg: AdaptiveRelocFollower(tg),
        "online_dp": lambda tg: OnlineDP([t.midi for t in tg]),
        "online_dtw_std": lambda tg: OnlineDTWStd([t.midi for t in tg]),
    }


def _score_targets(piece_notes) -> list[ScoreTarget]:
    return [ScoreTarget(f"n{i}", midi, onset, dur)
            for i, (onset, midi, dur) in enumerate(piece_notes)]


# ---------------------------------------------------------------------------
# 评价器契约(先于算法运行 — 违反直接失败)
# ---------------------------------------------------------------------------

def validate_generation() -> None:
    for pname, gen in PIECES.items():
        notes = gen()
        assert notes, f"{pname}: 空乐谱"
        last = -1.0
        for onset, midi, dur in notes:
            assert 0 <= midi <= 127, f"{pname}: midi {midi} 越界"
            assert dur > 0 and onset > last, f"{pname}: onset 非严格递增"
            last = onset
    pitch_map = {pn: {m for _o, m, _d in PIECES[pn]()} for pn in PIECES}
    onsets_map = {pn: [o for o, _m, _d in PIECES[pn]()] for pn in PIECES}
    for pname in PIECES:
        for sname, sfn in SCENARIOS.items():
            for seed in range(1, N_SEEDS + 1):
                notes = PIECES[pname]()
                ev, tr, tp, st = sfn(notes, np.random.default_rng(seed))
                assert len(ev) == len(tr) == len(tp), \
                    f"{pname}/{sname}: 长度不一致"
                assert ev[0][0] <= 1.0, f"{pname}/{sname}: 起始时间戳远离 0"
                for k in range(1, len(ev)):
                    assert ev[k][0] > ev[k - 1][0], \
                        f"{pname}/{sname}[{k}]: 时间倒退"
                for k, ((_t, midi), onset) in enumerate(zip(ev, tr)):
                    if onset is not None:
                        assert midi in pitch_map[pname], \
                            f"{pname}/{sname}[{k}]: 音高 {midi} 不在乐面内"
                        assert any(abs(onset - o) < 1e-6
                                   for o in onsets_map[pname]), \
                            f"{pname}/{sname}[{k}]: 真值 onset {onset} 不在乐面内"
    print(f"CONTRACT_OK: {len(PIECES)} 乐面 × {len(SCENARIOS)} 场景 × "
          f"{N_SEEDS} 种子 生成器不变量全部通过")


# ---------------------------------------------------------------------------
# 单次运行: 位置误差一律 = |估计拍位 − 真实 onset_beats|
# ---------------------------------------------------------------------------

def _run_one(follower, events, truth, tempo_truth, structure) -> dict:
    errs, tempo_errs, lats = [], [], []
    fpj = 0
    prev_est = None
    prev_onset = None
    drift = 0.0
    ests: list[float | None] = []
    for k, (t_sec, midi) in enumerate(events):
        t0 = time.perf_counter()
        out = follower.step(t_sec, midi)
        lats.append((time.perf_counter() - t0) * 1000)
        est = getattr(out, "estimated_beats", None)
        if est is None:
            est = getattr(out, "score_beats", None)
        if est is None:
            est = getattr(out, "onset_beats", 0.0)
        est = float(est)
        ests.append(est)
        if midi is None:
            # 停顿漂移: 静默观测期间估计的累计移动(应≈0 — 冻结语义)
            if prev_est is not None:
                drift += abs(est - prev_est)
            prev_est = est
            continue
        onset = truth[k]
        if onset is None:
            prev_est = None            # 不可归因: 增量判据重置
            continue
        errs.append(abs(est - onset))
        tr = getattr(out, "tempo_ratio", None)
        if tr is not None:
            tempo_errs.append(abs(tr - tempo_truth[k]))
        # 错误跳转(beat 口径): 真值无跳(|Δonset|≤0.5)而预测大跳(>1.0)
        if prev_est is not None and abs(est - prev_est) > 1.0 \
                and abs(onset - prev_onset) <= 0.5:
            fpj += 1
        prev_est = est
        prev_onset = onset

    # 结构事件恢复: 从结构事件起首个 |est−truth|≤0.5 的可归因事件
    recovery = {}
    for s_idx in structure:
        rec = None
        for kk in range(s_idx, len(events)):
            if truth[kk] is None or ests[kk] is None:
                continue
            if abs(ests[kk] - truth[kk]) <= 0.5:
                rec = {"notes": kk - s_idx,
                       "time_sec": round(events[kk][0] - events[s_idx][0], 3)}
                break
        recovery[s_idx] = rec

    return {
        "n_errs": len(errs),
        "beat_mae": round(float(np.mean(errs)), 4) if errs else None,
        "median_err": round(float(np.median(errs)), 4) if errs else None,
        "acc_01": round(float(np.mean([e <= 0.1 for e in errs])), 3) if errs else None,
        "acc_03": round(float(np.mean([e <= 0.3 for e in errs])), 3) if errs else None,
        "acc_05": round(float(np.mean([e <= 0.5 for e in errs])), 3) if errs else None,
        "tempo_mae": round(float(np.mean(tempo_errs)), 4) if tempo_errs else None,
        "false_jumps": fpj,
        "pause_drift_beats": round(drift, 4),
        "recovery": recovery,
        "p50_ms": round(float(np.percentile(lats, 50)), 3),
        "p95_ms": round(float(np.percentile(lats, 95)), 3),
    }


def main() -> int:
    validate_generation()
    arms = make_arms()
    rows: list[dict] = []

    for split, pieces in SPLITS.items():
        for pname in pieces:
            notes = PIECES[pname]()
            targets = _score_targets(notes)
            for sname, sfn in SCENARIOS.items():
                for seed in range(1, N_SEEDS + 1):
                    ev, tr, tp, st = sfn(notes, np.random.default_rng(seed))
                    for aname, factory in arms.items():
                        follower = factory(targets)
                        m = _run_one(follower, ev, tr, tp, st)
                        rows.append({"split": split, "piece": pname,
                                     "scenario": sname, "seed": seed,
                                     "arm": aname, **m})
    print(f"TRIALS_DONE rows={len(rows)}")
    _report(rows)
    print("ALIGN_BENCH_V2_OK")
    return 0


def _report(rows: list[dict]) -> None:
    arms_order = ["V04_greedy", "V04c_greedy_tempofix", "V21_beam",
                  "V21_tuned_rw4", "V22_adaptive", "online_dp", "online_dtw_std"]

    for split in SPLITS:
        sub = [r for r in rows if r["split"] == split]
        print(f"\n==== BEAT MAE [{split}] (mean over pieces×seeds) ====")
        print(f"{'scenario':20}" + "".join(f"{a[:14]:>16}" for a in arms_order))
        for sname in SCENARIOS:
            line = f"{sname:20}"
            for a in arms_order:
                vals = [r["beat_mae"] for r in sub
                        if r["arm"] == a and r["scenario"] == sname
                        and r["beat_mae"] is not None]
                v = sum(vals) / len(vals) if vals else float("nan")
                line += f"{v:>16.3f}"
            print(line)

    print("\n==== TEMPO MAE [ALL SPLITS] (tempo-reporting arms) ====")
    tempo_scen = ["normal", "accel", "ritard", "tempo_step", "repeat", "jump_long"]
    print(f"{'scenario':20}" + "".join(f"{a[:14]:>16}" for a in arms_order))
    for sname in tempo_scen:
        line = f"{sname:20}"
        for a in arms_order:
            vals = [r["tempo_mae"] for r in rows
                    if r["arm"] == a and r["scenario"] == sname
                    and r["tempo_mae"] is not None]
            v = sum(vals) / len(vals) if vals else float("nan")
            line += f"{v:>16.3f}"
        print(line)

    print("\n==== RECOVERY (结构事件: 成功率 / 平均恢复音符数 / 平均秒) ====")
    for a in arms_order:
        succ = tot = 0
        notes_l, time_l = [], []
        for r in rows:
            if r["arm"] != a:
                continue
            for rec in r["recovery"].values():
                tot += 1
                if rec is not None:
                    succ += 1
                    notes_l.append(rec["notes"])
                    time_l.append(rec["time_sec"])
        rate = succ / tot if tot else float("nan")
        mn = sum(notes_l) / len(notes_l) if notes_l else float("nan")
        mt = sum(time_l) / len(time_l) if time_l else float("nan")
        print(f"{a:26} rate={rate:.3f} notes={mn:.2f} time={mt:.2f}s (n={tot})")

    print("\n==== PAUSE DRIFT (beats, mean; 冻结语义应≈0) ====")
    for a in arms_order:
        vals = [r["pause_drift_beats"] for r in rows
                if r["arm"] == a and r["scenario"] in ("pause", "combo_pause_tempo")]
        if vals:
            print(f"{a:26} {sum(vals) / len(vals):.4f}")

    print("\n==== FALSE JUMPS (sum over all trials) ====")
    for a in arms_order:
        print(f"{a:26} {sum(r['false_jumps'] for r in rows if r['arm'] == a)}")

    print("\n==== LATENCY (ms, all trials) ====")
    for a in arms_order:
        p50s = [r["p50_ms"] for r in rows if r["arm"] == a]
        p95s = [r["p95_ms"] for r in rows if r["arm"] == a]
        print(f"{a:26} p50={float(np.mean(p50s)):.3f} p95max={max(p95s):.3f}")

    report = {
        "protocol": "Benchmark V2: 7 pieces × 13 scenarios × 3 seeds × 7 arms; "
                    "piece-level DEV/VAL/TEST split; position errors in real "
                    "onset_beats; synthetic performances; no real-performance claim",
        "matchmaker_hmm": MATCHMAKER_STATUS,
        "splits": SPLITS,
        "rows": rows,
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False))
    print(f"\nEVIDENCE_WRITTEN {OUT / 'report.json'}")


if __name__ == "__main__":
    sys.exit(main())
