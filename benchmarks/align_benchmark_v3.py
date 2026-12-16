"""ViolinSense-Align Benchmark V3 — VS-Align(V3) 统一评测。

相对 V2 协议的扩展:
  - 新乐面: rep2x_tail(A×2+独有尾, 重复段歧义) / aba(A-B-A 再现+尾) /
    uniq20(唯一音高, 错音连续段与静默跳转考题)
  - 新场景: 重复乐句歧义(中段跳入第二重复段) / 回跳+继续 /
    跨段跳转(跳过 B 直入再现段) / 回奏(da capo)+独有续尾 /
    错音连续段 / 静默跳转(漏音+跨段静默)
  - 对照臂: V04_greedy / V2_beam(V2.2) / online_dp / VSAlign + 4 消融
    (去结构先验 / 去自适应切换 / 去联合节奏观测 / 去置信度 HOLD)
  - 指标: committed/hypothesis beat MAE / 伴奏时序误差(秒) / 错误重定位 /
    恢复时间(事件数+秒) / HOLD 安全指标(不安全跟随率/误 HOLD 率) /
    实时因子 RTF / p50 延迟 / 置信度 ECE(校准检查, 如实报告)
  - 真值事件级, 全部使用真实 onset_beats(禁止 score_index 充当位置)

诚实边界:
  - 合成演奏(确定性节拍生成 + 受控扰动), 非真实演奏录音
  - 完全重复乐句的多解在信息论层面不可全辨识(音高序列相同): 相关场景
    同时度量 精度(committed MAE) 与 安全性(错误提交数/不安全跟随率),
    不把不可辨识歧义谎报为精度提升
  - V3 confidence/conf_calibrated 未概率校准 — ECE 检查结果如实随报告
  - Matchmaker/真实对齐数据集(B): 见 report["real_data_status"]
  - 参数为事先设定默认值, 本轮未做 DEV 调参扫描(如实声明)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from benchmarks.align_benchmark_v2 import (  # noqa: E402
    BEAT,
    N_SEEDS,
    PIECES as V2_PIECES,
    SCENARIOS as V2_SCENARIOS,
    SPLITS as V2_SPLITS,
    OnlineDP,
    _score_targets,
)
from engines.score_following.align_v22 import AdaptiveRelocFollower  # noqa: E402
from engines.score_following.align_v3 import (  # noqa: E402
    VSAlignFollower,
    VSAlignParams,
    calibration_ece,
)
from engines.score_following.online_align import (  # noqa: E402
    CausalScoreFollower,
    ScoreTarget,
)

BENCH_SUB = "align_benchmark_v3"


def _bench_out(sub: str) -> Path:
    """基准输出目录: VIOLINSENSE_BENCH_OUT > SLURM_JOB_ID > mkdtemp
    (与 align_benchmark.py/_bench_out 同一约定, 防并行互写)。"""
    env = os.environ.get("VIOLINSENSE_BENCH_OUT")
    if env:
        return Path(env) / sub
    job = os.environ.get("SLURM_JOB_ID")
    if job:
        return Path("/tmp/violinsense_bench") / job / sub
    import tempfile

    return Path(tempfile.mkdtemp(prefix="vs_bench_")) / sub


OUT = _bench_out(BENCH_SUB)
OUT.mkdir(parents=True, exist_ok=True)

REAL_DATA_STATUS = (
    "部分解锁: 集群无普通外网出口, 但 gh(api.github.com) 通道可用 — 已从"
    "公开仓库 pymatchmaker/matchmaker-benchmark-data 获取 valid fold 子集"
    "(2 batik Mozart + 1 asap Bach, CC BY-NC-SA 4.0, 研究评测用途); "
    "真实数据实验见 benchmarks/align_benchmark_v3_real.py(符号域: 真实演奏 "
    "MIDI note-on 流 + 官方 .match 逐音符对齐真值; 非音频跟随, 如实声明)"
)

# ---------------------------------------------------------------------------
# 新乐面(beat 基准: (onset_beats, midi, dur_beats), onset 严格递增)
# ---------------------------------------------------------------------------

_A = [60, 62, 64, 65, 67, 69, 71, 72]          # 重复段素材(段内唯一)
_B = [61, 63, 66, 68, 70, 73, 75, 77]          # 中间段(与 A 无共享音高)


def p_rep2x_tail():
    """A(8) ×2 + 独有续尾(4): 重复段歧义主考题乐面。"""
    pitches = _A + _A + [74, 76, 77, 79]
    return [(float(i), p, 1.0) for i, p in enumerate(pitches)]


def p_aba():
    """A(8) B(8) A(8) 尾(4): 跨段跳转/回跳考题(A-B-A 再现)。"""
    pitches = _A + _B + _A + [79, 81, 83, 84]
    return [(float(i), p, 1.0) for i, p in enumerate(pitches)]


def p_uniq20():
    """唯一音高 20 音(偶数网格, 步距 2): 错音 +3(奇数)不与任何目标碰撞。"""
    return [(float(i), 60 + 2 * i, 1.0) for i in range(20)]


V3_PIECES = {
    "rep2x_tail": p_rep2x_tail,
    "aba": p_aba,
    "uniq20": p_uniq20,
}

# ---------------------------------------------------------------------------
# 新场景(契约同 V2: (notes, rng) → (ev, tr, tp, structure[, kinds]);
# 连续演奏语义: 时间按音符时值累计 — 跳跃处不留伪停顿, 见 align_benchmark_v2)
# ---------------------------------------------------------------------------


def _play(order, notes, rng):
    """按乐谱索引序列连续演奏(真值 = 被奏索引的真实 onset_beats)。

    连续演奏语义: 时间按本次音符时值前进 — 跳跃处不留伪停顿
    (契约实证见 align_benchmark_v2._mk_jump)。
    """
    ev, tr, tp, t = [], [], [], 0.1
    for k_idx in order:
        _onset, midi, dur = notes[k_idx]
        t += dur * BEAT + float(rng.uniform(-0.02, 0.02))
        ev.append((round(t, 4), midi))
        tr.append(notes[k_idx][0])
        tp.append(1.0)
    return ev, tr, tp


def sc_dup_midjump(notes, rng):
    """重复乐句歧义: 奏 A(0..7) 后跳入第二重复段中段(12..) — 中段音高
    与第一段 4..7 完全相同, 歧义必须被表达且不提交错位。"""
    n = len(notes)
    order = list(range(8)) + list(range(12, n))
    ev, tr, tp = _play(order, notes, rng)
    structure = {8: "jump"}               # 事件 8 = 跳入第二段首事件
    return ev, tr, tp, structure


def sc_repeat_continue(notes, rng):
    """回跳+继续: 奏 0..7 → 回放 4..7 → 继续 8..(回跳后正确前进)。"""
    n = len(notes)
    order = list(range(8)) + list(range(4, 8)) + list(range(8, n))
    ev, tr, tp = _play(order, notes, rng)
    structure = {8: "repeat"}
    return ev, tr, tp, structure


def sc_cross_jump(notes, rng):
    """跨段跳转(aba): 奏 A(0..7) → 跳过 B 直入再现段(16..) —
    再现段与首段音高全同(不可辨识歧义), 主要度量安全性。"""
    n = len(notes)
    order = list(range(8)) + list(range(16, n))
    ev, tr, tp = _play(order, notes, rng)
    structure = {8: "jump"}
    return ev, tr, tp, structure


def sc_dacapo(notes, rng):
    """回奏(aba): 奏 A → da capo 重奏 A → 独有续尾(24..)消歧。"""
    n = len(notes)
    order = list(range(8)) + list(range(0, 8)) + list(range(24, n))
    ev, tr, tp = _play(order, notes, rng)
    structure = {8: "repeat"}
    return ev, tr, tp, structure


def sc_wrong_run(notes, rng):
    """错音连续段: idx 8..12 连续 +3 半音(保留意图位置真值, kinds 标注)。"""
    ev, tr, tp, t = [], [], [], 0.1
    prev = 0.0
    kinds = {}
    for k, (onset, midi, _d) in enumerate(notes):
        t += (onset - prev) * BEAT + float(rng.uniform(-0.02, 0.02))
        prev = onset
        wrong = 8 <= k <= 12
        ev.append((round(t, 4), midi + (3 if wrong else 0)))
        tr.append(onset)                  # 意图位置真值(P0.2 口径)
        tp.append(1.0)
        if wrong:
            kinds[len(ev) - 1] = "wrong"
    structure = {8: "wrong_run"}
    return ev, tr, tp, structure, kinds


def sc_silent_skip(notes, rng):
    """静默跳转: 奏 0..3 → 2.2s 静默(4×None) → 从 idx 8 继续(漏 4..7)。"""
    ev, tr, tp, structure, t = [], [], [], {}, 0.1
    prev = 0.0
    for k, (onset, midi, _d) in enumerate(notes):
        if k == 4:
            pause_start = t
            for j in range(1, 5):
                ev.append((round(pause_start + j * 0.55, 4), None))
                tr.append(None)
                tp.append(1.0)
            t = pause_start + 2.2
        if k < 4:
            t += (onset - prev) * BEAT + float(rng.uniform(-0.02, 0.02))
            prev = onset
            ev.append((round(t, 4), midi))
            tr.append(onset)
            tp.append(1.0)
        elif k >= 8:
            t += _d * BEAT + float(rng.uniform(-0.02, 0.02))
            ev.append((round(t, 4), midi))
            tr.append(onset)
            tp.append(1.0)
    structure[8] = "jump"                 # 静默后首事件
    return ev, tr, tp, structure


V3_SCENARIOS = {
    "dup_midjump": sc_dup_midjump,
    "repeat_continue": sc_repeat_continue,
    "cross_jump": sc_cross_jump,
    "dacapo": sc_dacapo,
    "wrong_run": sc_wrong_run,
    "silent_skip": sc_silent_skip,
}

# 新场景的指定乐面(场景依赖重复段结构, 不在任意乐面上空跑)
V3_SCENARIO_PIECES = {
    "dup_midjump": ["rep2x_tail"],
    "repeat_continue": ["rep2x_tail"],
    "cross_jump": ["aba"],
    "dacapo": ["aba"],
    "wrong_run": ["uniq20"],
    "silent_skip": ["uniq20"],
}

SPLITS_V3 = {
    "DEV": V2_SPLITS["DEV"] + ["uniq20"],
    "VAL": V2_SPLITS["VAL"] + ["rep2x_tail"],
    "TEST": V2_SPLITS["TEST"] + ["aba"],
}


# ---------------------------------------------------------------------------
# 生成器契约校验(先于算法运行 — 违反直接失败)
# ---------------------------------------------------------------------------

def validate_generation() -> None:
    all_pieces = {**V2_PIECES, **V3_PIECES}
    all_scenarios = {**V2_SCENARIOS, **V3_SCENARIOS}
    pitch_map = {pn: {m for _o, m, _d in all_pieces[pn]()} for pn in all_pieces}
    onsets_map = {pn: [o for o, _m, _d in all_pieces[pn]()] for pn in all_pieces}
    for pname, gen in all_pieces.items():
        notes = gen()
        assert notes, f"{pname}: 空乐谱"
        last = -1.0
        for onset, midi, dur in notes:
            assert 0 <= midi <= 127, f"{pname}: midi 越界"
            assert dur > 0 and onset > last, f"{pname}: onset 非严格递增"
            last = onset
    n_checked = 0
    for pname in all_pieces:
        for sname, sfn in all_scenarios.items():
            # 场景×乐面矩阵: V2 场景全乐面; V3 场景仅指定乐面
            if sname in V3_SCENARIO_PIECES and pname not in V3_SCENARIO_PIECES[sname]:
                continue
            if sname in V2_SCENARIOS and pname in V3_PIECES and pname == "aba":
                pass                    # V2 场景在 aba 上通用, 允许
            for seed in range(1, N_SEEDS + 1):
                notes = all_pieces[pname]()
                out = sfn(notes, np.random.default_rng(seed))
                ev, tr, tp = out[0], out[1], out[2]
                n_checked += 1
                assert len(ev) == len(tr) == len(tp), \
                    f"{pname}/{sname}: 长度不一致"
                assert ev[0][0] <= 1.0, f"{pname}/{sname}: 起始时间戳远离 0"
                for k in range(1, len(ev)):
                    assert ev[k][0] > ev[k - 1][0], \
                        f"{pname}/{sname}[{k}]: 时间倒退"
                for k, ((_t, midi), onset) in enumerate(zip(ev, tr)):
                    if onset is None:
                        continue
                    # 错音替换: +2(V2) 或 +3(uniq20 考题)保留意图真值
                    ok_pitch = (midi in pitch_map[pname]
                                or (midi - 2) in pitch_map[pname]
                                or (midi - 3) in pitch_map[pname])
                    assert ok_pitch, \
                        f"{pname}/{sname}[{k}]: 音高 {midi} 不在乐面内"
                    assert any(abs(onset - o) < 1e-6 for o in onsets_map[pname]), \
                        f"{pname}/{sname}[{k}]: 真值 onset {onset} 不在乐面内"
    print(f"CONTRACT_OK: {len(all_pieces)} 乐面 × {len(all_scenarios)} 场景 × "
          f"{N_SEEDS} 种子 ({n_checked} 组合) 生成器不变量全部通过")


# ---------------------------------------------------------------------------
# 对照臂
# ---------------------------------------------------------------------------

def make_arms():
    return {
        "V04_greedy": lambda tg: CausalScoreFollower(tg),
        # V2.2 已验收实现(本轮对照组)
        "V2_beam": lambda tg: AdaptiveRelocFollower(tg),
        "online_dp": lambda tg: OnlineDP(tg),
        "VSAlign": lambda tg: VSAlignFollower(tg),
        # 消融 1: 去结构先验
        "VSAlign_no_struct": lambda tg: VSAlignFollower(
            tg, params=VSAlignParams(struct_weight=0.0)),
        # 消融 2: 去自适应切换(固定 cw 阈值, 等效 V2.2 触发口径)
        "VSAlign_no_adaptive": lambda tg: VSAlignFollower(
            tg, params=VSAlignParams(adaptive_switch=False)),
        # 消融 3: 去联合节奏观测(λ_t=0, 纯音高+跳转代价)
        "VSAlign_no_rhythm": lambda tg: VSAlignFollower(
            tg, params=VSAlignParams(t_res_weight=0.0)),
        # 消融 4: 去置信度 HOLD/否决(安全性轴的归因对照)
        "VSAlign_no_hold": lambda tg: VSAlignFollower(
            tg, params=VSAlignParams(confidence_veto=False, hold_min=0.0)),
    }


ARMS_ORDER = list(make_arms().keys())
V3_ARMS = [a for a in ARMS_ORDER if a.startswith("VSAlign")]


# ---------------------------------------------------------------------------
# 单次运行评价(V3 口径: 在 V2 P0-D 基础上新增 伴奏时序秒/HOLD/RTF/校准)
# ---------------------------------------------------------------------------

def _run_one_v3(follower, events, truth, tempo_truth, structure, kinds=None):
    kinds = kinds or {}
    errs_h: list[float] = []
    errs_c: list[float] = []
    acc_timing: list[float] = []       # 伴奏时序误差(秒, committed 口径)
    tempo_errs: list[float] = []
    wrong_intent: list[float] = []
    lats: list[float] = []
    wrong_reloc = 0
    unsafe_follow = 0
    false_hold = 0
    n_attr = 0
    prev_cidx: int | None = None
    rec_pos: list[float | None] = []
    cal_pairs: list[tuple[float, bool]] = []
    has_v3conf = False
    for k, (t_sec, midi) in enumerate(events):
        t0 = time.perf_counter()
        out = follower.step(t_sec, midi)
        lats.append((time.perf_counter() - t0) * 1000)
        matched = float(getattr(out, "score_beats",
                                getattr(out, "onset_beats", 0.0)))
        cidx = getattr(out, "committed_index", None)
        committed = float(getattr(out, "committed_beats", matched)) \
            if (cidx is None or cidx >= 0) else matched
        # 真实错误重定位: committed 变更且新锚点距真值 >1 拍
        if (prev_cidx is not None and cidx is not None and cidx != prev_cidx
                and cidx >= 0 and midi is not None and truth[k] is not None
                and abs(committed - truth[k]) > 1.0):
            wrong_reloc += 1
        prev_cidx = cidx
        rec_pos.append(committed)
        hold = getattr(out, "hold", None)
        conf = getattr(out, "conf_calibrated", None)
        if conf is not None:
            has_v3conf = True
        tr = getattr(out, "tempo_ratio", None)
        if tr is not None and kinds.get(k) is None:
            tempo_errs.append(abs(tr - tempo_truth[k]))
        if midi is None or truth[k] is None:
            continue
        onset = truth[k]
        kind = kinds.get(k)
        if kind == "wrong":
            wrong_intent.append(abs(matched - onset))
            continue
        if kind == "insert":
            continue
        n_attr += 1
        errs_h.append(abs(matched - onset))
        errs_c.append(abs(committed - onset))
        acc_timing.append(abs(committed - onset) * BEAT)
        if hold is not None and cidx is not None and cidx >= 0:
            aligned = abs(committed - onset) <= 0.5
            if not hold and not aligned:
                unsafe_follow += 1     # 跟随中却错位(伴奏事故)
            if hold and aligned:
                false_hold += 1        # 对齐却 HOLD(可用性损失)
        if conf is not None and cidx is not None and cidx >= 0:
            cal_pairs.append((conf, abs(committed - onset) <= 0.5))

    # 恢复双判据(committed 口径: 首次命中 ≤0.5 + 稳定 ×3)
    recovery = {}
    commit_delays: list[int | None] = []
    struct_starts = sorted(structure)
    for si, s_idx in enumerate(struct_starts):
        nxt = struct_starts[si + 1] if si + 1 < len(struct_starts) else len(events)
        first = stable = None
        run = 0
        delay = None
        for kk in range(s_idx, nxt):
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

    span = events[-1][0] - events[0][0] + BEAT
    proc = sum(lats) / 1000.0
    return {
        "n_errs": len(errs_c),
        "hypothesis_mae": round(float(np.mean(errs_h)), 4) if errs_h else None,
        "committed_mae": round(float(np.mean(errs_c)), 4) if errs_c else None,
        "median_err": round(float(np.median(errs_c)), 4) if errs_c else None,
        "acc_03": round(float(np.mean([e <= 0.3 for e in errs_c])), 3) if errs_c else None,
        "acc_05": round(float(np.mean([e <= 0.5 for e in errs_c])), 3) if errs_c else None,
        "accomp_timing_err_sec": round(float(np.mean(acc_timing)), 4) if acc_timing else None,
        "wrong_intent_mae": round(float(np.mean(wrong_intent)), 4) if wrong_intent else None,
        "tempo_mae": round(float(np.mean(tempo_errs)), 4) if tempo_errs else None,
        "wrong_relocation_commits": wrong_reloc,
        "unsafe_follow_events": unsafe_follow,
        "false_hold_events": false_hold,
        "unsafe_follow_rate": round(unsafe_follow / n_attr, 4) if n_attr else None,
        "false_hold_rate": round(false_hold / n_attr, 4) if n_attr else None,
        "relocation_commit_delay_notes": (
            round(float(np.mean([d for d in commit_delays if d is not None])), 3)
            if any(d is not None for d in commit_delays) else None),
        "recovery": recovery,
        "rtf": round(proc / span, 6) if span > 0 else None,
        "p50_ms": round(float(np.percentile(lats, 50)), 3),
        "p95_ms": round(float(np.percentile(lats, 95)), 3),
        "has_calibrated_conf": has_v3conf,
        "_cal_pairs": cal_pairs,
    }


# ---------------------------------------------------------------------------
# 运行矩阵
# ---------------------------------------------------------------------------

def run_matrix() -> list[dict]:
    all_pieces = {**V2_PIECES, **V3_PIECES}
    all_scenarios = {**V2_SCENARIOS, **V3_SCENARIOS}
    arms = make_arms()
    combos: list[tuple[str, str]] = []
    for pname in V2_PIECES:
        for sname in V2_SCENARIOS:
            combos.append((pname, sname))
    for pname in V3_PIECES:
        for sname in V2_SCENARIOS:
            combos.append((pname, sname))
    for sname, pnames in V3_SCENARIO_PIECES.items():
        for pname in pnames:
            combos.append((pname, sname))

    rows: list[dict] = []
    cal_all: dict[str, list[tuple[float, bool]]] = {a: [] for a in ARMS_ORDER}
    for pname, sname in combos:
        notes = all_pieces[pname]()
        targets = _score_targets(notes)
        split = next((s for s, ps in SPLITS_V3.items() if pname in ps), "TEST")
        for seed in range(1, N_SEEDS + 1):
            out = all_scenarios[sname](notes, np.random.default_rng(seed))
            ev, tr, tp, st = out[0], out[1], out[2], out[3]
            kd = out[4] if len(out) > 4 else None
            for aname, factory in arms.items():
                follower = factory(targets)
                m = _run_one_v3(follower, ev, tr, tp, st, kd)
                cal_pairs = m.pop("_cal_pairs")
                cal_all[aname].extend(cal_pairs)
                rows.append({"split": split, "piece": pname,
                             "scenario": sname, "seed": seed,
                             "arm": aname, **m})
    return rows, cal_all


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------

def _cell(rows, arm, scenario, field, split=None):
    vals = [r[field] for r in rows
            if r["arm"] == arm and r["scenario"] == scenario
            and r[field] is not None
            and (split is None or r["split"] == split)]
    return sum(vals) / len(vals) if vals else float("nan")


def _table(rows, field, scenarios, arms, split=None, fmt="{:>11.3f}"):
    lines = [f"{'scenario':18}" + "".join(f"{a[:11]:>12}" for a in arms)]
    for s in scenarios:
        line = f"{s:18}"
        for a in arms:
            line += fmt.format(_cell(rows, a, s, field, split))
        lines.append(line)
    return lines


def main() -> int:
    validate_generation()
    t_start = time.time()
    rows, cal_all = run_matrix()
    print(f"TRIALS_DONE rows={len(rows)} elapsed={time.time() - t_start:.1f}s")

    v3_scen_names = list(V3_SCENARIOS)

    print("\n==== COMMITTED MAE [V3 新场景, mean over pieces×seeds] ====")
    for line in _table(rows, "committed_mae", v3_scen_names, ARMS_ORDER):
        print(line)
    print("\n==== COMMITTED MAE [TEST split, V2 场景延续] ====")
    for line in _table(rows, "committed_mae", list(V2_SCENARIOS), ARMS_ORDER,
                       split="TEST"):
        print(line)
    print("\n==== 错误重定位提交数 [V3 新场景, sum] ====")
    for line in _table(rows, "wrong_relocation_commits", v3_scen_names,
                       ARMS_ORDER, fmt="{:>11.0f}"):
        print(line)
    print("\n==== 不安全跟随率(跟随中错位, V3 新场景) ====")
    for line in _table(rows, "unsafe_follow_rate", v3_scen_names, ARMS_ORDER):
        print(line)
    print("\n==== 误 HOLD 率(对齐却等待, V3 新场景) ====")
    for line in _table(rows, "false_hold_rate", v3_scen_names, ARMS_ORDER):
        print(line)
    print("\n==== 伴奏时序误差(秒, V3 新场景) ====")
    for line in _table(rows, "accomp_timing_err_sec", v3_scen_names, ARMS_ORDER):
        print(line)
    print("\n==== 恢复(committed 口径: 稳定率 / 稳定事件数) ====")
    for a in ARMS_ORDER:
        sub = [r for r in rows if r["arm"] == a
               and r["scenario"] in v3_scen_names]
        succ = tot = 0
        notes_l = []
        for r in sub:
            for rec in r["recovery"].values():
                tot += 1
                if rec["stable"] is not None:
                    succ += 1
                    notes_l.append(rec["stable"]["notes"])
        rate = succ / tot if tot else float("nan")
        mn = sum(notes_l) / len(notes_l) if notes_l else float("nan")
        print(f"{a:22} stable={rate:.3f} notes={mn:.2f} (n={tot})")
    print("\n==== RTF / P50 延迟(全试验) ====")
    for a in ARMS_ORDER:
        rtfs = [r["rtf"] for r in rows if r["arm"] == a and r["rtf"] is not None]
        p50s = [r["p50_ms"] for r in rows if r["arm"] == a]
        print(f"{a:22} rtf={float(np.mean(rtfs)):.5f} p50={float(np.mean(p50s)):.3f}ms")

    # 置信度校准检查(只对暴露 conf_calibrated 的臂)
    ece_report = {}
    for a in V3_ARMS:
        ece_report[a] = calibration_ece(cal_all[a])

    sha = "unknown"
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()[:12]
    except Exception:
        pass
    job = os.environ.get("SLURM_JOB_ID", "manual")

    report = {
        "protocol": ("Benchmark V3 (VS-Align): 10 pieces × (14 V2 + 6 V3) "
                     "scenarios × 3 seeds × 8 arms (4 对照 + 4 消融); "
                     "committed_mae = 伴奏口径主指标; accomp_timing_err_sec; "
                     "wrong_relocation_commits; unsafe/false hold; RTF/p50; "
                     "ECE 校准检查(VSAlign 臂); synthetic performances only"),
        "git_sha": sha,
        "slurm_job_id": job,
        "honesty": {
            "synthetic_data": True,
            "real_alignment_data": REAL_DATA_STATUS,
            "confidence_calibrated": False,
            "confidence_note": ("conf_calibrated 为归一化束内度量, 未经概率校准; "
                                "ECE 为检查结果, 如实报告不修调"),
            "identifiability_note": ("完全重复乐句多解在音高序列层面不可全辨识; "
                                     "相关场景同时报告精度与安全性"),
            "param_tuning": "默认参数, 本轮无 DEV 调参扫描",
            "unresolvable_scenarios": ["cross_jump"],
        },
        "ece": ece_report,
        "splits": SPLITS_V3,
        "rows": rows,
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False))

    # 消融表 + 指标表(md, 小文件归档用)
    md = ["# VS-Align V3 基准报告", "",
          f"- Git SHA: `{sha}`  JobID: `{job}`", "",
          "## 消融表(committed MAE, V3 新场景)", ""]
    md += ["```", *_table(rows, "committed_mae", v3_scen_names, ARMS_ORDER), "```", ""]
    md += ["## 消融表(错误重定位提交数)", "",
           "```", *_table(rows, "wrong_relocation_commits", v3_scen_names,
                          ARMS_ORDER, fmt="{:>11.0f}"), "```", ""]
    md += ["## 安全性(不安全跟随率 / 误 HOLD 率)", "",
           "```", *_table(rows, "unsafe_follow_rate", v3_scen_names, ARMS_ORDER),
           "```", "```", *_table(rows, "false_hold_rate", v3_scen_names,
                                 ARMS_ORDER), "```", ""]
    md += ["## 恢复 / 时序 / 实时性", ""]
    for a in ARMS_ORDER:
        sub = [r for r in rows if r["arm"] == a
               and r["scenario"] in v3_scen_names]
        tot = succ = 0
        for r in sub:
            for rec in r["recovery"].values():
                tot += 1
                if rec["stable"] is not None:
                    succ += 1
        rtf = float(np.mean([r["rtf"] for r in rows
                             if r["arm"] == a and r["rtf"] is not None]))
        p50 = float(np.mean([r["p50_ms"] for r in rows if r["arm"] == a]))
        md.append(f"- {a}: stable_recovery={succ / tot if tot else float('nan'):.3f} "
                  f"(n={tot}), rtf={rtf:.5f}, p50={p50:.3f}ms")
    md += ["", "## 置信度校准检查(ECE, 未校准声明见 report.json)", ""]
    for a, e in ece_report.items():
        md.append(f"- {a}: ECE={e['ece']} (n={e['n']})")
    md += ["", "## 诚实边界", "",
           f"- 真实数据(实验 B): {REAL_DATA_STATUS}",
           "- 合成演奏; confidence 未概率校准; cross_jump 场景为不可辨识歧义"
           "(安全性口径)。"]
    (OUT / "report.md").write_text("\n".join(md), encoding="utf-8")

    print(f"\nECE: " + ", ".join(
        f"{a}={e['ece']}" for a, e in ece_report.items()))
    print(f"EVIDENCE_WRITTEN {OUT / 'report.json'}")
    print("ALIGN_BENCH_V3_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
