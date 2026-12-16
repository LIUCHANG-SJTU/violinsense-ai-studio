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
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from engines.score_following.align_v2 import (  # noqa: E402
    AlignV2Params,
    BeamSearchFollower,
)
from engines.score_following.align_v22 import (  # noqa: E402
    AdaptiveRelocFollower,
    AdaptiveRelocParams,
)
from engines.score_following.greedy_v04c import GreedyTempoFixed  # noqa: E402
from engines.score_following.online_align import (  # noqa: E402
    CausalScoreFollower,
    ScoreTarget,
)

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


OUT = _bench_out("align_benchmark_v2")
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
    """错音替换: 保留意图位置真值(P0.2) — kinds 标注 "wrong" 供分类评价。"""
    wrong = set(rng.choice(len(notes), size=2, replace=False))
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    for k, (onset, midi, _d) in enumerate(notes):
        t += _onset_time(onset - prev, 1.0, rng)
        prev = onset
        ev.append((t, midi + (2 if k in wrong else 0)))
        tr.append(onset)                       # 意图位置保留(P0.2, 非 None)
        tp.append(1.0)
    kinds = {k: "wrong" for k in wrong}
    return ev, tr, tp, {}, kinds


def sc_inserted(notes, rng):
    """插入音(P0.2 新场景): 额外演奏前音重复 — truth=None(不可归因),
    kinds 标注 "insert" 单独统计, 不混入错音口径。"""
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    kinds = {}
    inserted = 0
    for k, (onset, midi, _d) in enumerate(notes):
        if k in (5, 11) and k > 0:
            # 插入音 = 重复前一个音高, 占一拍时长(连续演奏)
            t += _onset_time(notes[k - 1][2], 1.0, rng)
            ev.append((t, notes[k - 1][1]))
            tr.append(None)
            tp.append(1.0)
            kinds[len(ev) - 1] = "insert"
            inserted += 1
        t += _onset_time(onset - prev, 1.0, rng)
        prev = onset
        ev.append((t, midi)); tr.append(onset); tp.append(1.0)
    return ev, tr, tp, {}, kinds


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
            if times >= 2 and j == mid_hi + (mid_hi - mid_lo):
                structure[j] = "repeat"   # 第二次回放 — 两次真实结构事件(P0.2)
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
    "inserted": sc_inserted,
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
    """朴素在线局部 DP(如实标注: 非全局 DTW 规整)。
    P0.2 坐标修正: 持有真实 ScoreTarget, 返回 targets[pos] 的真实 onset。"""

    def __init__(self, targets: list[ScoreTarget]) -> None:
        self.targets = targets
        n = len(targets)
        self.col = np.full(n, np.inf)
        self.col[0] = 0.0
        self.pos = 0

    def step(self, _t: float, midi: int | None) -> ScoreTarget:
        if midi is not None:
            new = np.empty(len(self.targets))
            for i, t in enumerate(self.targets):
                cost = 0.0 if t.midi == midi else 1.0 + min(abs(t.midi - midi), 6) * 0.25
                best_prev = self.col[i]
                if i > 0:
                    best_prev = min(best_prev, self.col[i - 1])
                if i + 1 < len(self.col):
                    best_prev = min(best_prev, self.col[i + 1])
                new[i] = best_prev + cost
            self.col = new
        self.pos = int(np.argmin(self.col))
        return self.targets[self.pos]


class OnlineDTWStd:
    """标准在线 DTW(对照臂): 逐观测列扩展 + 累计代价, (对角/水平/垂直)步模式。
    P0.2 坐标修正: 返回 targets[pos] 的真实 onset_beats(非音符索引)。"""

    def __init__(self, targets: list[ScoreTarget]) -> None:
        self.n = len(targets)
        self.targets = targets
        self.D = np.full(self.n, np.inf)
        self.D[0] = 0.0

    def step(self, _t: float, midi: int | None) -> ScoreTarget:
        if midi is not None:
            new = np.empty(self.n)
            run = np.inf
            for j, t in enumerate(self.targets):
                c = 0.0 if t.midi == midi else 1.0 + min(abs(t.midi - midi), 6) * 0.25
                best = min(self.D[j],
                           self.D[j - 1] if j else np.inf, run)
                run = best + c
                new[j] = run
            self.D = new
        pos = int(np.argmin(self.D))
        return self.targets[pos]


def make_arms():
    return {
        "V04_greedy": lambda tg: CausalScoreFollower(tg),
        "V04c_greedy_tempofix": lambda tg: GreedyTempoFixed(tg),
        # V2.1 对照 = 本轮共同修正版(含提交门控, 产品语义)
        "V21_beam": lambda tg: BeamSearchFollower(tg),
        "V21_tuned_rw4": lambda tg: BeamSearchFollower(
            tg, params=AlignV2Params(resync_after_wrong=4)),
        "V22_adaptive": lambda tg: AdaptiveRelocFollower(tg),
        # V2.2 原始研究口径(commit_gate=False) — 固定对照, 评审要求保留
        "V22_ungated": lambda tg: AdaptiveRelocFollower(
            tg, params=AdaptiveRelocParams(commit_gate=False)),
        "online_dp": lambda tg: OnlineDP(tg),
        "online_dtw_std": lambda tg: OnlineDTWStd(tg),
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
                out = sfn(notes, np.random.default_rng(seed))
                ev, tr, tp = out[0], out[1], out[2]
                assert len(ev) == len(tr) == len(tp), \
                    f"{pname}/{sname}: 长度不一致"
                assert ev[0][0] <= 1.0, f"{pname}/{sname}: 起始时间戳远离 0"
                for k in range(1, len(ev)):
                    assert ev[k][0] > ev[k - 1][0], \
                        f"{pname}/{sname}[{k}]: 时间倒退"
                for k, ((_t, midi), onset) in enumerate(zip(ev, tr)):
                    if onset is not None:
                        # 错音替换 = 意图音高+2(P0.2 意图真值) — 允许该派生
                        assert midi in pitch_map[pname] or (midi - 2) in pitch_map[pname], \
                            f"{pname}/{sname}[{k}]: 音高 {midi} 不在乐面内"
                        assert any(abs(onset - o) < 1e-6
                                   for o in onsets_map[pname]), \
                            f"{pname}/{sname}[{k}]: 真值 onset {onset} 不在乐面内"
    print(f"CONTRACT_OK: {len(PIECES)} 乐面 × {len(SCENARIOS)} 场景 × "
          f"{N_SEEDS} 种子 生成器不变量全部通过")


# ---------------------------------------------------------------------------
# 单次运行: 位置误差一律 = |估计拍位 − 真实 onset_beats|
# ---------------------------------------------------------------------------

def _run_one(follower, events, truth, tempo_truth, structure, kinds=None) -> dict:
    """P0-D 产品口径:
    - hypothesis_mae: matched onset(最佳假设锚点, 研究口径)
    - committed_mae: committed_beats(伴奏唯一合法锚点, 产品口径); 无门控
      字段的臂回退 matched(如实同值)
    - transport_mae: estimated_beats(tracking 态单独)
    - false_hypothesis_jumps / false_committed_jumps: 位移差 |Δpred−Δtruth|>1.0
    - relocalization_commit_delay_notes: 结构事件起 committed 首次命中音符数
    - pending_duration_sec / safety_pause_rate: 门控状态(无字段臂=缺省)
    - 恢复双判据(首次命中 + 稳定×3)一律 committed 口径
    """
    kinds = kinds or {}
    errs_h: list[float] = []
    errs_c: list[float] = []
    transport_errs: list[float] = []
    tempo_errs: list[float] = []
    wrong_intent_errs: list[float] = []
    lats: list[float] = []
    fpj_h = fpj_c = wrong_dir = 0
    wrong_reloc = 0
    prev_cidx: int | None = None
    prev_matched = prev_committed = prev_onset = None
    prev_t = None
    drift = 0.0
    pending_sec = 0.0
    n_safety = n_stateful = 0
    rec_pos: list[float | None] = []
    has_committed = False
    for k, (t_sec, midi) in enumerate(events):
        t0 = time.perf_counter()
        out = follower.step(t_sec, midi)
        lats.append((time.perf_counter() - t0) * 1000)
        matched = getattr(out, "score_beats", None)
        if matched is None:
            matched = getattr(out, "onset_beats", 0.0)
        matched = float(matched)
        transport = getattr(out, "estimated_beats", None)   # 缺失=如实缺省
        committed_idx = getattr(out, "committed_index", None)
        if committed_idx is not None:
            has_committed = True
        committed = float(getattr(out, "committed_beats", matched)) \
            if (committed_idx is None or committed_idx >= 0) else float(matched)
        # 真实错误重定位(P0.3): committed_index 变化且新锚点距当前真值
        # >1.0 拍 — 与"位移误差"(含延迟提交)分列
        if (prev_cidx is not None and committed_idx is not None
                and committed_idx != prev_cidx and committed_idx >= 0
                and midi is not None and truth[k] is not None
                and abs(committed - truth[k]) > 1.0):
            wrong_reloc += 1
        prev_cidx = committed_idx
        rec_pos.append(committed)
        state = getattr(out, "state", None)
        if state == "safety_pause":
            n_safety += 1
        if state is not None:
            n_stateful += 1
        pend = getattr(out, "relocalization_pending", None)
        if pend and prev_t is not None:
            pending_sec += max(0.0, t_sec - prev_t)
        prev_t = t_sec
        if midi is None:
            tr_est = transport if transport is not None else committed
            if prev_matched is not None:
                drift += abs(tr_est - prev_matched)
            prev_matched = matched
            prev_committed = committed
            continue
        onset = truth[k]
        kind = kinds.get(k)
        tr = getattr(out, "tempo_ratio", None)
        if tr is not None and kind is None:
            tempo_errs.append(abs(tr - tempo_truth[k]))
        if onset is None:
            prev_matched = None
            prev_committed = None
            continue
        if kind == "wrong":
            # 错音替换: 保留意图位置 — 评价跟随器相对意图的位置
            wrong_intent_errs.append(abs(matched - onset))
            prev_matched = matched
            prev_committed = committed
            prev_onset = onset
            continue
        if kind == "insert":
            prev_matched = None      # 插入音: 增量判据重置, 不进任何误差
            prev_committed = None
            continue
        errs_h.append(abs(matched - onset))
        errs_c.append(abs(committed - onset))
        if transport is not None and (state or "tracking") == "tracking":
            transport_errs.append(abs(transport - onset))
        if prev_matched is not None:
            d_true = onset - prev_onset
            if abs((matched - prev_matched) - d_true) > 1.0:
                fpj_h += 1           # 位移错误(覆盖方向与距离)
            if abs((committed - prev_committed) - d_true) > 1.0:
                fpj_c += 1
            if abs(matched - prev_matched) > 1.0 and abs(d_true) <= 0.5 \
                    and ((matched - prev_matched) > 0) != (d_true > 0):
                wrong_dir += 1
        prev_matched = matched
        prev_committed = committed
        prev_onset = onset

    # 恢复双判据 + 重定位提交延迟(committed 口径)
    # 不跨下一个结构事件计算前一次稳定恢复(P0.3)
    recovery = {}
    commit_delays: list[int | None] = []
    struct_starts = sorted(structure)
    for si, s_idx in enumerate(struct_starts):
        next_s = struct_starts[si + 1] if si + 1 < len(struct_starts) else len(events)
        first = None
        stable = None
        run = 0
        delay = None
        for kk in range(s_idx, next_s):
            if truth[kk] is None or kinds.get(kk) or rec_pos[kk] is None:
                continue
            if abs(rec_pos[kk] - truth[kk]) <= 0.5:
                if first is None:
                    first = {"notes": kk - s_idx,
                             "time_sec": round(events[kk][0] - events[s_idx][0], 3)}
                    delay = kk - s_idx
                run += 1
                if run >= 3:
                    stable = dict(first, stable_sec=round(
                        events[kk][0] - events[s_idx][0], 3))
                    break
            else:
                run = 0
        recovery[s_idx] = {"first": first, "stable": stable}
        commit_delays.append(delay)

    return {
        "n_errs": len(errs_c),
        "hypothesis_mae": round(float(np.mean(errs_h)), 4) if errs_h else None,
        "committed_mae": round(float(np.mean(errs_c)), 4) if errs_c else None,
        "median_err": round(float(np.median(errs_c)), 4) if errs_c else None,
        "acc_01": round(float(np.mean([e <= 0.1 for e in errs_c])), 3) if errs_c else None,
        "acc_03": round(float(np.mean([e <= 0.3 for e in errs_c])), 3) if errs_c else None,
        "acc_05": round(float(np.mean([e <= 0.5 for e in errs_c])), 3) if errs_c else None,
        "transport_mae": round(float(np.mean(transport_errs)), 4) if transport_errs else None,
        "wrong_intent_mae": round(float(np.mean(wrong_intent_errs)), 4) if wrong_intent_errs else None,
        "tempo_mae": round(float(np.mean(tempo_errs)), 4) if tempo_errs else None,
        "false_hypothesis_jumps": fpj_h,
        "false_committed_jumps": fpj_c,
        "wrong_relocation_commits": wrong_reloc,
        "wrong_direction_jumps": wrong_dir,
        "relocalization_commit_delay_notes": (
            round(float(np.mean([d for d in commit_delays if d is not None])), 3)
            if any(d is not None for d in commit_delays) else None),
        "pending_duration_sec": round(pending_sec, 3) if has_committed else None,
        "safety_pause_rate": round(n_safety / n_stateful, 4) if n_stateful else None,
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
                    out = sfn(notes, np.random.default_rng(seed))
                    ev, tr, tp, st = out[0], out[1], out[2], out[3]
                    kd = out[4] if len(out) > 4 else None
                    for aname, factory in arms.items():
                        follower = factory(targets)
                        m = _run_one(follower, ev, tr, tp, st, kd)
                        rows.append({"split": split, "piece": pname,
                                     "scenario": sname, "seed": seed,
                                     "arm": aname, **m})
    print(f"TRIALS_DONE rows={len(rows)}")
    _report(rows)
    print("ALIGN_BENCH_V2_OK")
    return 0


def _report(rows: list[dict]) -> None:
    arms_order = ["V04_greedy", "V04c_greedy_tempofix", "V21_beam",
                  "V21_tuned_rw4", "V22_adaptive", "V22_ungated",
                  "online_dp", "online_dtw_std"]

    for split in SPLITS:
        sub = [r for r in rows if r["split"] == split]
        print(f"\n==== COMMITTED MAE [{split}] (伴奏口径, mean over pieces×seeds) ====")
        print(f"{'scenario':20}" + "".join(f"{a[:14]:>16}" for a in arms_order))
        for sname in SCENARIOS:
            line = f"{sname:20}"
            for a in arms_order:
                vals = [r["committed_mae"] for r in sub
                        if r["arm"] == a and r["scenario"] == sname
                        and r["committed_mae"] is not None]
                v = sum(vals) / len(vals) if vals else float("nan")
                line += f"{v:>16.3f}"
            print(line)

    sub = [r for r in rows if r["split"] == "TEST"]
    print("\n==== HYPOTHESIS MAE [TEST] (研究口径) ====")
    print(f"{'scenario':20}" + "".join(f"{a[:14]:>16}" for a in arms_order))
    for sname in SCENARIOS:
        line = f"{sname:20}"
        for a in arms_order:
            vals = [r["hypothesis_mae"] for r in sub
                    if r["arm"] == a and r["scenario"] == sname
                    and r["hypothesis_mae"] is not None]
            v = sum(vals) / len(vals) if vals else float("nan")
            line += f"{v:>16.3f}"
        print(line)

    print("\n==== PENDING 时长(s) / 提交延迟(音符, 结构事件) [ALL] ====")
    for a in arms_order:
        pv = [r["pending_duration_sec"] for r in rows
              if r["arm"] == a and r.get("pending_duration_sec") is not None]
        dv = [r["relocalization_commit_delay_notes"] for r in rows
              if r["arm"] == a and r.get("relocalization_commit_delay_notes") is not None]
        ps = sum(pv) / len(pv) if pv else float("nan")
        dm = sum(dv) / len(dv) if dv else float("nan")
        print(f"{a:26} pending={ps:.2f}s delay={dm:.2f}")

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

    print("\n==== RECOVERY (committed 口径: 稳定恢复率 / 首次命中 / 稳定秒) ====")
    for a in arms_order:
        succ = tot = first_hit = 0
        notes_l, time_l = [], []
        for r in rows:
            if r["arm"] != a:
                continue
            for rec in r["recovery"].values():
                tot += 1
                if rec["first"] is not None:
                    first_hit += 1
                if rec["stable"] is not None:
                    succ += 1
                    notes_l.append(rec["stable"]["notes"])
                    time_l.append(rec["stable"]["time_sec"])
        rate = succ / tot if tot else float("nan")
        fr = first_hit / tot if tot else float("nan")
        mn = sum(notes_l) / len(notes_l) if notes_l else float("nan")
        mt = sum(time_l) / len(time_l) if time_l else float("nan")
        print(f"{a:26} stable={rate:.3f} first={fr:.3f} notes={mn:.2f} "
              f"time={mt:.2f}s (n={tot})")

    print("\n==== PAUSE DRIFT (beats, mean; 冻结语义应≈0) ====")
    for a in arms_order:
        vals = [r["pause_drift_beats"] for r in rows
                if r["arm"] == a and r["scenario"] in ("pause", "combo_pause_tempo")]
        if vals:
            print(f"{a:26} {sum(vals) / len(vals):.4f}")

    print("\n==== FALSE JUMPS (sum: committed / hypothesis) ====")
    for a in arms_order:
        fc = sum(r["false_committed_jumps"] for r in rows if r["arm"] == a)
        fh = sum(r["false_hypothesis_jumps"] for r in rows if r["arm"] == a)
        print(f"{a:26} committed={fc} hypothesis={fh}")

    print("\n==== LATENCY (ms, all trials) ====")
    for a in arms_order:
        p50s = [r["p50_ms"] for r in rows if r["arm"] == a]
        p95s = [r["p95_ms"] for r in rows if r["arm"] == a]
        print(f"{a:26} p50={float(np.mean(p50s)):.3f} p95max={max(p95s):.3f}")

    report = {
        "protocol": "Benchmark V2 (P0-D product metrics): 7 pieces × 14 "
                    "scenarios × 3 seeds × 8 arms; piece-level DEV/VAL/TEST "
                    "split; committed_mae = accompanist-facing primary metric; "
                    "hypothesis_mae = research metric (matched onset); "
                    "transport separate; recovery first-hit + stable(×3) on "
                    "committed; commit-delay/pending/safety-rate per arm; "
                    "synthetic performances; no real-performance claim",
        "historical_note": "rows in ≤add87f5 runs used beat_mae=score_beats "
                           "(hypothesis) only — retained as historical "
                           "baseline; do not compare against P0-D committed "
                           "metrics",
        "evaluator_note": "≤2e4cb63 runs: DP/DTW rows used NOTE INDEX as "
                          "beats and V2 finished-end transport mixed into "
                          "event errors — INVALID for those cross-arm "
                          "comparisons; this run fixes coordinates (P0.2). "
                          "Do not cite pre-P0.2 DP/DTW numbers.",
        "matchmaker_hmm": MATCHMAKER_STATUS,
        "splits": SPLITS,
        "rows": rows,
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False))
    print(f"\nEVIDENCE_WRITTEN {OUT / 'report.json'}")


if __name__ == "__main__":
    sys.exit(main())
