"""ViolinSense-Arrange: three deterministic arrangement solver baselines (V1.0 H).

EN: Given a flat MusicIR-style note list ({midi, onset_beats, dur_beats}) and a
    target instrument, produce a playable arrangement annotated with
    fingering/string/fret/hand, plus a total cost and score-fidelity metrics.
    Three solver baselines over the SAME candidate lattice and the SAME cost
    model (engines/arrange/instruments.py):
      - arrange_greedy: per-note local argmin (no lookahead) — cheap, myopic;
      - arrange_dp:     exact Viterbi/DP over the full sequence — the optimal
                        assignment on this cost model (guaranteed <= greedy);
      - arrange_beam:   beam search (default width 4) — tunable approximation
                        between the two (>= dp, since it explores a subset).
    Guarantees / honesty rules:
      - Deterministic: canonical note order (onset, midi, input_index),
        canonical candidate order, first-occurrence tie-breaking; no RNG.
      - Unplayable notes are NEVER dropped: they are emitted with
        unplayable=true + a machine-readable reason, and (where the cost model
        can see them) charged W_PLAYABLE.
      - Rhythm is never altered; pitch changes only via whole-octave
        transposition, each octave charged W_OCTAVE (multi-objective knob).
    Known modeling boundary (documented, not hidden): solver cost contains
    PAIRWISE same-onset terms only; group-level conflicts (e.g. 3-note piano
    clusters, non-adjacent guitar string conflicts) are caught by the
    post-solve audit in instruments.audit_group, which is the authoritative
    playability source. For monophonic input the audit is empty and
    dp <= greedy holds exactly (greedy's path is a valid DP path).

ZH: 给定扁平 MusicIR 风格音符表({midi, onset_beats, dur_beats})与目标乐器,
    产出带指法/弦位/品位/手位标注的可演奏编配, 以及总代价与原谱保真度。
    三种求解基线共享同一候选格与同一代价模型(engines/arrange/instruments.py):
      - arrange_greedy: 逐音局部 argmin(无前瞻), 便宜但短视;
      - arrange_dp:     全序列精确 Viterbi/DP — 本代价模型下的最优指派
                        (保证 <= greedy);
      - arrange_beam:   Beam Search(默认宽度 4)— 两者之间的可调近似
                        (>= dp, 因为只探索子集)。
    保证与诚实规则:
      - 确定性: 音符规范排序 (onset, midi, input_index), 候选规范排序,
        平局取首现; 无随机源;
      - 不可演奏音符绝不静默丢弃: 如实输出 unplayable=true + 机器可读原因,
        并在代价模型可见处计入 W_PLAYABLE;
      - 节奏永不改动; 音高只做整八度移调, 每八度计入 W_OCTAVE(多目标旋钮)。
    已知建模边界(明示非隐藏): 求解器代价只含同拍成对项; 组级冲突(如三音
    钢琴簇、吉他非相邻同弦冲突)由求解后的 instruments.audit_group 复核捕获,
    该审计是可演奏性的权威判据。单声部输入时审计为空, dp <= greedy 严格成立
    (greedy 的路径是 DP 图中的合法路径)。

    Consumers / 消费方: backend/app/api/arrange.py (POST /api/v1/arrange),
    benchmarks/arrange_baselines.py, backend/tests/test_arrange.py.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .instruments import (
    MAX_NOTES_ENGINE,
    W_PLAYABLE,
    Fingering,
    audit_group,
    build_candidates,
    get_spec,
    pitch_name,
    transition_cost,
    validate_midi,
)

ENGINE_ID = "engines.arrange.arranger.v1"
METHODS = ("greedy", "dp", "beam")
_BEAM_MIN, _BEAM_MAX = 1, 64


@dataclass(frozen=True)
class _PreparedNote:
    """规范化后的输入音符 / Canonicalized input note (order fixed, types validated)."""

    input_index: int
    midi: int
    onset: float
    dur: float


@dataclass
class ArrangeResult:
    """编配结果(内存形态; to_dict() 为端点/基准的 JSON 形态)
    / Arrangement result (in-memory; to_dict() is the JSON shape for the
    endpoint and the benchmark)."""

    target: str
    method: str
    beam: int
    notes: list[dict]
    total_cost: float
    pitch_ratio: float
    rhythm_ratio: float
    transposed_count: int
    n_unplayable: int

    def to_dict(self) -> dict:
        """JSON 序列化形态(浮点统一 6 位小数, 保证字节级可比)
        / JSON shape (floats rounded to 6 decimals for byte-stable comparisons)."""
        return {
            "engine": ENGINE_ID,
            "target": self.target,
            "method": self.method,
            "beam": self.beam,
            "n_notes": len(self.notes),
            "transposed_count": self.transposed_count,
            "n_unplayable": self.n_unplayable,
            "total_cost": round(self.total_cost, 6),
            "avg_cost_per_note": round(self.total_cost / len(self.notes), 6),
            "fidelity": {
                "pitch_ratio": round(self.pitch_ratio, 6),
                "rhythm_ratio": round(self.rhythm_ratio, 6),
            },
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# 输入规范化 / Input canonicalization
# ---------------------------------------------------------------------------
def _parse_note(raw: object, idx: int) -> _PreparedNote:
    """校验并规范化单个音符字典 / Validate & canonicalize one note dict.

    缺字段/越界/类型错一律 ValueError(API 层已用 pydantic 先挡一轮,
    这里是引擎侧防御, 保证独立使用时同样安全)。
    Missing/out-of-range/mistyped fields raise ValueError (the API layer
    pre-validates with pydantic; this is the engine-side defense so standalone
    use is equally safe).
    """
    if not isinstance(raw, dict):
        raise ValueError(f"notes[{idx}] must be an object, got {type(raw).__name__}")
    for key in ("midi", "onset_beats", "dur_beats"):
        if key not in raw:
            raise ValueError(f"notes[{idx}] missing required field {key!r}")
    midi = validate_midi(raw["midi"])
    onset = raw["onset_beats"]
    dur = raw["dur_beats"]
    for name, val in (("onset_beats", onset), ("dur_beats", dur)):
        if isinstance(val, bool) or not isinstance(val, (int, float, np.integer, np.floating)):
            raise ValueError(f"notes[{idx}].{name} must be a number, got {val!r}")
        if not np.isfinite(float(val)):
            raise ValueError(f"notes[{idx}].{name} must be finite, got {val!r}")
    onset_f = float(onset)
    dur_f = float(dur)
    if onset_f < 0.0:
        raise ValueError(f"notes[{idx}].onset_beats must be >= 0, got {onset_f}")
    if dur_f <= 0.0:
        raise ValueError(f"notes[{idx}].dur_beats must be > 0, got {dur_f}")
    return _PreparedNote(input_index=idx, midi=midi, onset=onset_f, dur=dur_f)


def _prepare(musicir_notes: list[dict], target: str) -> tuple[list[_PreparedNote], list[list], list[bool]]:
    """排序 + 候选 + 同拍标志 / Sort + candidates + same-onset flags.

    规范序: (onset, midi, input_index) — 使同拍音符相邻、平局确定
    / Canonical order: (onset, midi, input_index) — same-onset notes become
    adjacent and ties are decided deterministically. 复音超限罚项直接并入
    候选 unary(三种求解器因此零改动共享) / polyphony-excess penalties are
    folded into candidate unary costs so all three solvers share them untouched.
    """
    if not isinstance(musicir_notes, (list, tuple)) or len(musicir_notes) == 0:
        raise ValueError("musicir_notes must be a non-empty list of note objects")
    if len(musicir_notes) > MAX_NOTES_ENGINE:
        raise ValueError(f"musicir_notes exceeds engine cap {MAX_NOTES_ENGINE}")
    spec = get_spec(target)  # 顺带校验 target / validates target as a side effect
    records = [_parse_note(raw, i) for i, raw in enumerate(musicir_notes)]
    records.sort(key=lambda r: (r.onset, r.midi, r.input_index))

    # 同拍组大小(连续段) → 超复音符项 / same-onset group sizes -> polyphony excess
    group_size = [1] * len(records)
    run_start = 0
    for i in range(1, len(records) + 1):
        if i == len(records) or records[i].onset != records[run_start].onset:
            size = i - run_start
            for j in range(run_start, i):
                group_size[j] = size
            run_start = i

    candidates: list[list] = []
    for i, rec in enumerate(records):
        layer = build_candidates(rec.midi, target)
        pen = W_PLAYABLE if group_size[i] > spec.max_polyphony else 0.0
        if not layer:
            # 防御分支: 有效 MIDI 下不应发生(音域覆盖已验证); 如实降级
            # Defensive branch: unreachable for valid MIDI (coverage asserted);
            # degrade honestly if data tables are ever edited.
            layer = [_null_state(target, pen)]
        elif pen:
            layer = [_with_extra_unary(c, pen) for c in layer]
        candidates.append(layer)

    same_onset = [False] + [records[i].onset == records[i - 1].onset for i in range(1, len(records))]
    return records, candidates, same_onset


def _null_state(target: str, pen: float):
    """防御性空态(不可演奏占位) / Defensive null state (unplayable placeholder)."""
    return Fingering(octave_shift=0, midi=0, string_index=-1, hand="",
                     offset=0, position=0, open=False, finger=-1,
                     unary=W_PLAYABLE + pen, null_state=True)


def _with_extra_unary(cand, pen: float):
    """复制候选并追加罚项(纯函数, 不改原候选) / Copy a candidate with an extra unary penalty."""
    return Fingering(octave_shift=cand.octave_shift, midi=cand.midi,
                     string_index=cand.string_index, hand=cand.hand,
                     offset=cand.offset, position=cand.position, open=cand.open,
                     finger=cand.finger, unary=cand.unary + pen,
                     null_state=cand.null_state)


# ---------------------------------------------------------------------------
# 三种求解基线 / Three solver baselines
# ---------------------------------------------------------------------------
def _solve_greedy(cands: list[list], same_onset: list[bool], target: str):
    """逐音贪心: 每步取 (自身代价 + 由上一选定状态的转移) 的最小者
    / Per-note greedy: locally minimize unary + transition from the previous
    CHOSEN state. No lookahead — myopic by design (that is the baseline)."""
    states, total = [], 0.0
    prev = None
    for i, layer in enumerate(cands):
        best_k, best_c = 0, None
        for k, cand in enumerate(layer):
            c = cand.unary + (transition_cost(target, prev, cand, same_onset[i]) if i else 0.0)
            if best_c is None or c < best_c:  # 严格 < → 规范序首现胜出 / strict < → first canonical wins
                best_k, best_c = k, c
        states.append(layer[best_k])
        total += best_c
        prev = layer[best_k]
    return states, total


def _solve_dp(cands: list[list], same_onset: list[bool], target: str):
    """全序列精确 DP(Viterbi): 状态=音高可行指法, 代价=指法移动+声部保持+罚项
    / Exact full-sequence DP (Viterbi): states = feasible fingerings per pitch;
    costs = fingering movement + voice keeping + playability penalties."""
    n = len(cands)
    row = [c.unary for c in cands[0]]
    back: list[list[int]] = []
    for i in range(1, n):
        prev_layer, so = cands[i - 1], same_onset[i]
        new_row, bp = [], []
        for cur in cands[i]:
            base = cur.unary
            best_j, best_c = 0, None
            for j, prev_c in enumerate(prev_layer):
                c = row[j] + base + transition_cost(target, prev_c, cur, so)
                if best_c is None or c < best_c:
                    best_j, best_c = j, c
            new_row.append(best_c)
            bp.append(best_j)
        back.append(bp)
        row = new_row
    k = int(np.argmin(np.asarray(row, dtype=np.float64)))  # 首现平局 / first-occurrence tie-break
    total = float(row[k])
    idx_path = [k]
    for bp in reversed(back):
        k = bp[k]
        idx_path.append(k)
    idx_path.reverse()
    states = [cands[i][idx_path[i]] for i in range(n)]
    return states, total


def _solve_beam(cands: list[list], same_onset: list[bool], target: str, beam: int):
    """Beam Search: 每步保留代价最小的 beam 条部分路径; 平局按候选索引字典序
    / Beam search: keep the `beam` cheapest partial paths per step; ties broken
    lexicographically by candidate indices (deterministic)."""
    entries: list[tuple[float, tuple[int, ...], tuple]] = []
    for k, cand in enumerate(cands[0]):
        entries.append((cand.unary, (k,), (cand,)))
    entries.sort(key=lambda e: (e[0], e[1]))
    entries = entries[:beam]
    for i in range(1, len(cands)):
        so = same_onset[i]
        expanded: list[tuple[float, tuple[int, ...], tuple]] = []
        for cost, tb, states in entries:
            prev = states[-1]
            for k, cand in enumerate(cands[i]):
                c = cost + cand.unary + transition_cost(target, prev, cand, so)
                expanded.append((c, tb + (k,), states + (cand,)))
        expanded.sort(key=lambda e: (e[0], e[1]))
        entries = expanded[:beam]
    best_cost, _, best_states = entries[0]
    return list(best_states), best_cost


# ---------------------------------------------------------------------------
# 结果装配 / Result assembly
# ---------------------------------------------------------------------------
def _assemble(target: str, method: str, beam: int,
              records: list[_PreparedNote], states: list, total: float,
              raw_notes: list[dict]) -> ArrangeResult:
    """审计 + 逐音符标注 + 保真度统计 / Audit + per-note annotation + fidelity stats.

    保真度以"输出 vs 原始输入"逐音比对(经 input_index 映射回原表),
    而非与规范化副本自比 — 这样装配层的任何时移/丢音都会真实反映在比例里。
    Fidelity compares the EMITTED output against the ORIGINAL raw input
    (mapped back via input_index), not against the canonicalized copy — so
    any assembly-layer time shift or dropped note would honestly lower it.
    """
    flags = audit_group(target, states, [r.onset for r in records])
    notes: list[dict] = []
    unchanged_pitch = 0
    unchanged_rhythm = 0
    transposed = 0
    for i, (rec, st) in enumerate(zip(records, states)):
        if rec.midi == st.midi:
            unchanged_pitch += 1
        if st.octave_shift != 0:
            transposed += 1
        raw = raw_notes[rec.input_index]
        if float(raw["onset_beats"]) == rec.onset and float(raw["dur_beats"]) == rec.dur:
            unchanged_rhythm += 1
        unplayable = bool(st.null_state) or i in flags
        reason = flags.get(i) or ("no_feasible_fingering" if st.null_state else None)
        notes.append({
            "index": i,
            "input_index": rec.input_index,
            "midi_original": rec.midi,
            "midi_arranged": st.midi,
            "pitch_name": pitch_name(st.midi),
            "octave_shift": st.octave_shift,
            "onset_beats": rec.onset,
            "dur_beats": rec.dur,
            "unplayable": unplayable,
            "reason": reason,
            "fingering": None if st.null_state else st.annotation(target),
        })
    n = len(records)
    return ArrangeResult(
        target=target, method=method, beam=beam, notes=notes,
        total_cost=total,
        pitch_ratio=unchanged_pitch / n,
        rhythm_ratio=unchanged_rhythm / n,
        transposed_count=transposed,
        n_unplayable=sum(1 for d in notes if d["unplayable"]),
    )


# ---------------------------------------------------------------------------
# 公共入口 / Public entry points (task contract signatures)
# ---------------------------------------------------------------------------
def arrange_greedy(musicir_notes: list[dict], target_instrument: str) -> ArrangeResult:
    """逐音贪心编配 / Greedy per-note arrangement baseline."""
    records, cands, same_onset = _prepare(musicir_notes, target_instrument)
    states, total = _solve_greedy(cands, same_onset, target_instrument)
    return _assemble(target_instrument, "greedy", 0, records, states, total, musicir_notes)


def arrange_dp(musicir_notes: list[dict], target_instrument: str) -> ArrangeResult:
    """全序列 DP 编配(本代价模型下最优) / Full-sequence DP arrangement (optimal on this model)."""
    records, cands, same_onset = _prepare(musicir_notes, target_instrument)
    states, total = _solve_dp(cands, same_onset, target_instrument)
    return _assemble(target_instrument, "dp", 0, records, states, total, musicir_notes)


def arrange_beam(musicir_notes: list[dict], target_instrument: str, beam: int = 4) -> ArrangeResult:
    """Beam Search 编配(宽度可调) / Beam-search arrangement with tunable width."""
    if not _BEAM_MIN <= int(beam) <= _BEAM_MAX:
        raise ValueError(f"beam must be in [{_BEAM_MIN}, {_BEAM_MAX}], got {beam}")
    records, cands, same_onset = _prepare(musicir_notes, target_instrument)
    states, total = _solve_beam(cands, same_onset, target_instrument, int(beam))
    return _assemble(target_instrument, "beam", int(beam), records, states, total, musicir_notes)


def arrange_notes(musicir_notes: list[dict], target_instrument: str,
                  method: str = "dp", beam: int = 4) -> ArrangeResult:
    """方法分发入口(API 层调用) / Method dispatcher (used by the API layer)."""
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}; expected one of {METHODS}")
    if method == "greedy":
        return arrange_greedy(musicir_notes, target_instrument)
    if method == "dp":
        return arrange_dp(musicir_notes, target_instrument)
    return arrange_beam(musicir_notes, target_instrument, beam)
