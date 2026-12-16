"""ViolinSense-Arrange: constraint-guided multi-objective arrangement (V1.0 R5 VS-Arrange).

EN: Cross-instrument structured arrangement on top of engines/arrange (violin /
    piano / guitar). Extends the single-objective fingering-cost solvers with an
    EXPLICIT weighted objective:

        J(S) = w_fingering * FingeringCost(S)          # fingering / playability
             + w_melody    * MelodyShiftCost(S)        # melody fidelity (octave shifts of melody voice)
             + w_harmony   * HarmonyShiftCost(S)       # harmony fidelity (revoicing of non-melody voice)
             + w_smooth    * VoiceSmoothCost(S)        # voice continuity (rank-matched leaps)
             + w_cross     * VoiceCrossingCost(S)      # voice-crossing minimization
             + w_difficulty * |DiffHeuristic(S) - target_difficulty|  # difficulty deviation

    Explicit definitions (metric honesty):
      - Melody voice: per same-onset group, the note(s) with the highest ORIGINAL
        midi (ties: all top notes are melody). Rhythm is never altered; pitch
        changes only via whole-octave transposition, so the pitch-CLASS content
        of every chord is invariant BY CONSTRUCTION — harmony fidelity therefore
        targets chord REGISTER ROLES: the original bass note must stay lowest
        and the original soprano must stay highest in the arranged group.
      - Voice smoothness: rank-matched |Δmidi| between adjacent onset groups
        (rank r of group g vs rank min(r, |g-1|-1) of group g-1).
      - Voice crossing: within a group, a pair (i, j), original midi_i <
        midi_j, whose ARRANGED order is reversed (midi_i > midi_j).
      - Difficulty: HEURISTIC 0..10 estimate (never player-validated; the
        metric key itself carries the "heuristic" label).

    Hard constraints (enforced by construction when hard_constraints=True):
      range (via candidate generation), piano same-hand span <= 14, guitar
      same-string conflict + fretted frame <= 5, violin double-stop adjacency
      + frame <= 7. Violations that are INPUT-UNAVOIDABLE (e.g. more notes in
      one onset group than the instrument's polyphony) are reported honestly
      in `violations`, never dropped. Post-solve instruments.audit_group stays
      the authoritative playability recheck.

    Solvers (all deterministic; the annealer uses a FIXED seed):
      - "group_beam":   weighted beam search over ONSET-GROUP composite states
                        (exact incremental objective except the global difficulty
                        term, which only whole-solution refinement can see);
      - "local_search": first-improvement hill climbing on candidate indices
                        with the FULL objective (incl. difficulty term);
      - "anneal":       simulated annealing, seeded numpy RNG (default seed 0),
                        full objective; best-ever solution returned.
      Baselines greedy/dp/beam from arranger.py remain available unchanged and
      are compared on the same metric vector in benchmarks/vs_arrange_benchmark.py.

    Pareto output: arrange_pareto() returns THREE comparable candidates
    (melody-fidelity-max / playability-max / difficulty-fit) under three frozen
    weight profiles, each with its full metric vector, pairwise distinctness,
    and dominance analysis. NO single "best" arrangement is claimed.

    Traceability: every note carries provenance kept / transposed / reassigned /
    revoiced and a per-note violations list; results carry the original score,
    arrangement version, weights used, and the violation record.

ZH: 跨乐器结构化编配引擎(V1.0 R5 VS-Arrange), 在 engines/arrange 单目标指法
    代价之上引入显式加权多目标函数(见上式与各显式定义)。诚实边界:
      - 主旋律 = 同拍组内原 midi 最高的音(并列全算旋律); 节奏永不改动;
        音高只做整八度移调 → 和弦音级内容构造性不变, 因此和声保真目标是
        "和弦音区角色": 原低音须仍最低、原高音(旋律)须仍最高;
      - 声部连续性 = 相邻同拍组的同声部行 |Δmidi|; 声部交错 = 组内原序被
        颠倒的音对;
      - 难度 = 启发式 0..10 估计(未经演奏者验证, 指标键名自带 heuristic 标签);
      - 硬约束(默认按构造满足): 音域 / 钢琴单手跨度 / 吉他同弦冲突与按品框架 /
        小提琴双音邻弦框架; 输入本身不可满足的违规(如同拍音数超复音上限)
        如实写入 violations, 绝不静默丢弃; 求解后 audit_group 复核仍为权威;
      - 求解器: group_beam(组态加权束搜索, 除全局难度项外逐项精确) /
        local_search(全目标首改进爬山) / anneal(固定种子模拟退火);
        既有 greedy/dp/beam 基线不动, 在同一指标向量下对照;
      - Pareto 输出三个方向候选(旋律保真最高 / 可演奏性最高 / 难度最贴合),
        各带完整指标向量 + 两两差异度 + 支配分析, 不宣称单一最优;
      - 可追溯: 逐音 provenance(kept/transposed/reassigned/revoiced) + 违规
        记录 + 所用权重 + 编配版本。

    Consumers / 消费方: engines/arrange/export.py, benchmarks/vs_arrange_benchmark.py,
    backend/tests/test_vs_arrange.py. API contract extension proposal: see the
    delivery report (backend/app/api/arrange.py routing left untouched per task).
"""
from __future__ import annotations

import heapq
import time
from dataclasses import dataclass, field, replace

import numpy as np

from .arranger import _parse_note
from .instruments import (
    ENGINE_ID as _FINGERING_ENGINE_ID,
    Fingering,
    audit_group,
    build_candidates,
    get_spec,
    pitch_name,
    transition_cost,
)

ENGINE_ID = "engines.arrange.multi_objective.v1"
ARRANGEMENT_VERSION = "vs-arrange-v1"
SOLVERS = ("group_beam", "local_search", "anneal")
DIRECTIONS = ("melody", "playability", "difficulty")

# 每组枚举的组合态上限(最优优先枚举, 超限截断只会丢掉预序更差的态)
# / Cap on composite states enumerated per onset group (best-first order, so
#   truncation only ever drops states ranked worse under the unary pre-order).
GROUP_STATE_CAP = 256
_BEAM_MIN, _BEAM_MAX = 1, 16
_ANNEAL_SEED_DEFAULT = 0
# 局部搜索预算上限(确定性, 运行时间有界) / Local-search budget caps.
_LS_MAX_SWEEPS = 300
_LS_MAX_EVALS = 60000
# 退火步数 = 系数 x 音符数, 封顶; 温度计划固定 / SA budget + fixed schedule.
_SA_STEP_FACTOR = 60
_SA_MAX_STEPS = 20000
_SA_T0, _SA_COOLING = 1.0, 0.995
# 大跳阈值(半音): 声部连续性/难度里的"跳进"定义 / leap threshold in semitones.
LEAP_SEMITONES = 7
# 难度归一常数(显式, 启发式) / explicit heuristic normalization constants.
_DIFF_UNARY_NORM = 6.0     # 平均指法自身代价的饱和点 / saturation point of mean fingering unary
_DIFF_DENSITY_NORM = 8.0   # 每拍音符数饱和点 / notes-per-beat saturation point


# ---------------------------------------------------------------------------
# 权重与档案 / Weights and frozen profiles
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ArrangeWeights:
    """显式多目标权重(全部可配置; 消融=置零) / Explicit multi-objective weights
    (all configurable; an ablation is a weight set to 0)."""

    w_melody: float = 1.0        # 旋律声部每八度移位代价 / melody fidelity cost per octave shift
    w_harmony: float = 1.0       # 非旋律声部每八度移位代价 / revoicing cost per octave shift
    w_smooth: float = 0.05       # 声部连续性: 同声部行每半音 / voice continuity per semitone (rank-matched)
    w_cross: float = 2.0         # 每对声部交错罚项 / penalty per inverted voice pair
    w_fingering: float = 1.0     # 指法代价缩放(instruments.py 原语) / scale on the base fingering cost
    w_difficulty: float = 0.8    # 难度偏离代价 / difficulty-deviation cost
    target_difficulty: float = 3.0   # 目标难度等级(启发式 0..10) / target level (heuristic 0..10)
    hard_constraints: bool = True    # True=违反组合按构造排除 / True=violating combos excluded by construction

    def with_ablations(self, disable: tuple[str, ...]) -> "ArrangeWeights":
        """消融开关: 返回置零指定项的权重副本(纯函数) / Ablation helper: return a
        copy with the named terms zeroed (pure function; used by the benchmark)."""
        allowed = ("w_smooth", "w_fingering", "w_difficulty", "w_melody",
                   "w_harmony", "w_cross")
        for name in disable:
            if name not in allowed:
                raise ValueError(f"unknown ablation term {name!r}; expected subset of {allowed}")
        return replace(self, **{name: 0.0 for name in disable})


# 三个 Pareto 方向的冻结权重档案(难度档的 target 随用户参数替换)。
# 档案间刻意拉开保真/可演奏性/难度的相对权重, 使三方向候选在存在权衡余地的
# 输入上实质分化; 对无权衡余地的输入(如全在域内的单旋律)候选一致、差异度
# 为 0 — 这也如实记录, 不伪造分化。
# / Frozen weight profiles for the three Pareto directions (the difficulty
#   profile's target is substituted with the user's requested level). Profiles
#   deliberately separate the relative fidelity/playability/difficulty weights
#   so candidates genuinely diverge where a trade-off exists; on inputs with no
#   room for one (e.g. fully in-range monophonic melodies) candidates coincide
#   and the 0 distinctness is recorded honestly, never faked.
WEIGHT_PROFILES: dict[str, ArrangeWeights] = {
    "melody": ArrangeWeights(w_melody=3.0, w_harmony=1.0, w_smooth=0.005,
                             w_cross=1.0, w_fingering=0.5, w_difficulty=0.0),
    "playability": ArrangeWeights(w_melody=0.2, w_harmony=0.3, w_smooth=0.20,
                                  w_cross=4.0, w_fingering=2.5, w_difficulty=0.0),
    "difficulty": ArrangeWeights(w_melody=0.5, w_harmony=0.5, w_smooth=0.10,
                                 w_cross=2.0, w_fingering=1.0, w_difficulty=25.0),
}


# ---------------------------------------------------------------------------
# 问题准备 / Problem preparation
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class _Group:
    """一个同拍组 / One same-onset group (indices into the canonical records)."""

    start: int
    end: int                    # exclusive
    melody: tuple[bool, ...]    # per note: original top pitch => melody voice


def _prepare(musicir_notes: list[dict], target: str):
    """规范化输入: 排序 + 候选层 + 同拍组 + 旋律标志
    / Canonicalize input: sort + candidate layers + onset groups + melody flags."""
    if not isinstance(musicir_notes, (list, tuple)) or len(musicir_notes) == 0:
        raise ValueError("musicir_notes must be a non-empty list of note objects")
    spec = get_spec(target)  # 校验 target / validates target

    records = [_parse_note(raw, i) for i, raw in enumerate(musicir_notes)]
    records.sort(key=lambda r: (r.onset, r.midi, r.input_index))

    # 同拍组(连续段) + 旋律标志(组内原 midi 最高) / onset groups + melody flags
    groups: list[_Group] = []
    run = 0
    for i in range(1, len(records) + 1):
        if i == len(records) or records[i].onset != records[run].onset:
            top = max(r.midi for r in records[run:i])
            melody = tuple(r.midi == top for r in records[run:i])
            groups.append(_Group(start=run, end=i, melody=melody))
            run = i

    layers: list[list[Fingering]] = []
    for rec in records:
        layer = build_candidates(rec.midi, target)
        if not layer:  # 防御分支(有效 MIDI 下不发生) / defensive; unreachable for valid MIDI
            layer = [_null_state()]
        layers.append(layer)
    return records, layers, groups, spec


def _null_state() -> Fingering:
    """防御性空态(不可演奏占位) / Defensive unplayable placeholder state."""
    return Fingering(octave_shift=0, midi=0, string_index=-1, hand="",
                     offset=0, position=0, open=False, finger=-1,
                     unary=50.0, null_state=True)


# ---------------------------------------------------------------------------
# 组合态枚举(硬约束按构造满足) / Composite group states (hard constraints by construction)
# ---------------------------------------------------------------------------
def _pair_hard_ok(target: str, spec, placed: tuple, cand: Fingering) -> bool:
    """增量硬约束检查: 新音须与组内已放音两两相容
    / Incremental hard-constraint check: the new note must be pairwise compatible
    with every already-placed note. Span-type constraints are pairwise properties
    (a subset's span equals some pair's distance), so the incremental pairwise
    check is exact, not an approximation."""
    if target == "piano":
        span = spec.hand_span or 14
        for p in placed:
            if p.hand == cand.hand and abs(p.midi - cand.midi) > span:
                return False
        return True
    if target == "guitar":
        for p in placed:
            if p.string_index == cand.string_index:
                return False  # 同弦冲突 / same-string conflict
            if p.offset > 0 and cand.offset > 0 and abs(p.offset - cand.offset) > 5:
                return False  # 按品框架 > 5 品 / fretted frame span > 5 frets
        return True
    # violin: 双音须相邻弦且手框架 <= 7(与 instruments 判据一致)
    # / violin double stop: adjacent strings + hand frame <= 7.
    for p in placed:
        if abs(p.string_index - cand.string_index) != 1 or abs(p.offset - cand.offset) > 7:
            return False
    return True


@dataclass(frozen=True)
class _GroupState:
    """组合态: 该组每音的指法 + 预算的组内可分解代价
    / Composite state: one fingering per note of the group + precomputed intra-group decomposable cost."""

    states: tuple           # tuple[Fingering] (group notes, canonical ascending order)
    raw_unary: float        # 未加权指法自身代价和(供指标) / unscaled fingering unary sum (metrics)
    internal_cost: float    # 组内加权代价(可分解部分) / weighted intra-group decomposable cost
    infeasible_group: bool  # 来自无剪枝回退(硬约束不可满足) / from the no-prune fallback


def _enumerate_group_states(target: str, spec, records, group: _Group,
                            layers, weights: ArrangeWeights) -> list[_GroupState]:
    """最优优先枚举一组全部(或截断的)可行组合态
    / Best-first enumeration of all (or capped) feasible composite states of one group.

    hard_constraints=True 且物理可满足时, 违反硬约束的组合根本不会生成(按构造
    满足); 剪枝后为空(输入物理不可满足)则回退为不剪枝 + 如实记违规。
    With hard_constraints=True and a physically satisfiable input, violating
    composites are never generated; if pruning empties the set (physically
    unsatisfiable input) we fall back to unpruned enumeration + honest violations.
    """
    idxs = list(range(group.start, group.end))
    n = len(idxs)
    over_polyphony = n > spec.max_polyphony  # 输入本身超复音上限 / input exceeds polyphony cap
    prune = weights.hard_constraints and not over_polyphony

    heap: list[tuple[float, int, tuple, tuple]] = []  # (cum_unary, seq, placed_states, layer_picks)
    seq = 0
    for k, cand in enumerate(layers[idxs[0]]):
        if prune and not _pair_hard_ok(target, spec, (), cand):
            continue
        heap.append((cand.unary, seq, (cand,), (k,)))
        seq += 1
    heapq.heapify(heap)

    out: list[_GroupState] = []
    while heap and len(out) < GROUP_STATE_CAP:
        cum, _, placed, picks = heapq.heappop(heap)
        depth = len(placed)
        if depth == n:
            # prune=False 仅因超复音而跳过剪枝时, 组态并未被证明不可满足
            # (硬违规由 audit_group 求解后复核) → 不标 infeasible。
            # / When pruning was skipped only because of polyphony excess, the
            #   states are unvalidated, NOT proven infeasible (hard violations
            #   are still caught post-solve by audit_group) → do not flag.
            out.append(_build_group_state(target, records, group, placed, picks,
                                          weights, infeasible=False))
            continue
        nxt = layers[idxs[depth]]
        for k, cand in enumerate(nxt):
            if prune and not _pair_hard_ok(target, spec, placed, cand):
                continue
            heapq.heappush(heap, (cum + cand.unary, seq, placed + (cand,), picks + (k,)))
            seq += 1

    if not out:
        # 硬约束剪枝把整组排空 → 输入物理不可满足: 回退不剪枝, 如实记违规
        # / Pruning emptied the group → physically unsatisfiable input; fall
        #   back to unpruned enumeration and record violations honestly.
        heap = [(layers[idxs[0]][k].unary, k, (layers[idxs[0]][k],), (k,))
                for k in range(len(layers[idxs[0]]))]
        heapq.heapify(heap)
        seq = len(heap)
        while heap and len(out) < GROUP_STATE_CAP:
            cum, _, placed, picks = heapq.heappop(heap)
            depth = len(placed)
            if depth == n:
                out.append(_build_group_state(target, records, group, placed,
                                              picks, weights, infeasible=True))
                continue
            nxt = layers[idxs[depth]]
            for k, cand in enumerate(nxt):
                heapq.heappush(heap, (cum + cand.unary, seq, placed + (cand,), picks + (k,)))
                seq += 1
        if not out:  # 双重防御(层非空时不会发生) / double defense; unreachable when layers are non-empty
            out.append(_GroupState(states=tuple(_null_state() for _ in idxs),
                                   raw_unary=50.0, internal_cost=50.0,
                                   infeasible_group=True))
    return out


def _build_group_state(target, records, group: _Group, placed, picks,
                       weights: ArrangeWeights, infeasible: bool) -> _GroupState:
    """组装组合态: 指法代价 + 保真移位项 + 组内相邻转移 + 声部交错(全对)
    / Assemble a composite state: fingering cost + fidelity shift terms +
    adjacent-rank transitions + voice crossings (all pairs)."""
    del picks  # 仅枚举路径用; 组合态不携带 / only for enumeration bookkeeping
    raw_unary = sum(s.unary for s in placed)
    cost = weights.w_fingering * raw_unary
    for rec, st, is_mel in zip(records[group.start:group.end], placed, group.melody):
        shift = abs(st.octave_shift)
        cost += weights.w_melody * shift if is_mel else weights.w_harmony * shift
    for j in range(1, len(placed)):
        cost += weights.w_fingering * transition_cost(
            target, placed[j - 1], placed[j], same_onset=True)
    cross = 0
    for a in range(len(placed)):
        for b in range(a + 1, len(placed)):
            if records[group.start + a].midi < records[group.start + b].midi \
                    and placed[a].midi > placed[b].midi:
                cross += 1
    cost += weights.w_cross * cross
    return _GroupState(states=tuple(placed), raw_unary=raw_unary,
                       internal_cost=cost, infeasible_group=infeasible)


def _group_transition(target: str, weights: ArrangeWeights,
                      prev_state: _GroupState, cur_state: _GroupState) -> float:
    """相邻同拍组间转移: 同声部行平滑 + 链边界指法移动
    / Transition between adjacent groups: rank-matched smoothness + fingering
    movement across the canonical chain boundary."""
    a, b = prev_state.states, cur_state.states
    smooth = sum(abs(b[r].midi - a[min(r, len(a) - 1)].midi) for r in range(len(b)))
    return weights.w_smooth * smooth \
        + weights.w_fingering * transition_cost(target, a[-1], b[0], same_onset=False)


# ---------------------------------------------------------------------------
# 全解目标函数(含全局难度项; 供局部搜索/退火) / Full objective (whole solution,
# incl. global difficulty term; consumed by local search / annealing)
# ---------------------------------------------------------------------------
class _Problem:
    """打包的编配问题(一次准备, 多次求值) / Packaged arrangement problem
    (prepared once, objective evaluated many times)."""

    def __init__(self, musicir_notes: list[dict], target: str, weights: ArrangeWeights):
        self.target = target
        self.weights = weights
        self.records, self.layers, self.groups, self.spec = _prepare(musicir_notes, target)
        self.group_states: list[list[_GroupState]] = [
            _enumerate_group_states(target, self.spec, self.records, g, self.layers, weights)
            for g in self.groups
        ]
        self.n = len(self.records)

    # -- 全解可分解部分(由组态拼接) / decomposable part from group states --
    def decomposable_cost(self, pick_vec: tuple[int, ...]) -> float:
        """pick_vec = 每组所选组合态下标 / pick_vec = chosen composite-state index per group."""
        w = self.weights
        total = 0.0
        prev = None
        for g, st in zip(self.groups, (self.group_states[gi][pick_vec[gi]]
                                       for gi in range(len(self.groups)))):
            total += st.internal_cost
            if prev is not None:
                total += _group_transition(self.target, w, prev, st)
            prev = st
        return total

    def full_objective_pickvec(self, pick_vec: tuple[int, ...]) -> float:
        """全目标 J(S)(可分解项 + 全局难度项), 作用在组合态空间上。
        组合态已按构造满足硬约束 → 该空间内任何解都不引入硬违规。
        / Full objective J(S) (decomposable terms + the global difficulty term)
        over the composite-state space. Composite states satisfy the hard
        constraints BY CONSTRUCTION, so no solution in this space can introduce
        a hard violation — this is what keeps local search / annealing honest."""
        total = self.decomposable_cost(pick_vec)
        if self.weights.w_difficulty:
            diff = difficulty_score(self.target, self.records, self.groups,
                                    self.states_of(pick_vec))
            total += self.weights.w_difficulty * abs(diff - self.weights.target_difficulty)
        return total

    def states_of(self, pick_vec: tuple[int, ...]) -> list[Fingering]:
        """展平为逐音指法 / Flatten the chosen group states into per-note fingerings."""
        out: list[Fingering] = []
        for gi, g in enumerate(self.groups):
            out.extend(self.group_states[gi][pick_vec[gi]].states)
        return out

    def melody_flags(self) -> list[bool]:
        flags: list[bool] = []
        for g in self.groups:
            flags.extend(g.melody)
        return flags

    def beam_pick_vec(self, beam: int) -> tuple[int, ...]:
        """组态加权束搜索 / Weighted beam search over composite group states.
        除全局难度项外逐项精确(难度项由局部精化阶段处理, 见 solve_local_search)。
        Exact incremental objective except the global difficulty term (handled
        by the local-refinement stage in solve_local_search / solve_anneal)."""
        entries: list[tuple[float, tuple[int, ...]]] = []
        for si, st in enumerate(self.group_states[0]):
            entries.append((st.internal_cost, (si,)))
        entries.sort(key=lambda e: (e[0], e[1]))
        entries = entries[:beam]
        for gi in range(1, len(self.group_states)):
            expanded: list[tuple[float, tuple[int, ...]]] = []
            prev_states = {e[1][-1]: self.group_states[gi - 1][e[1][-1]] for e in entries}
            for cost, path in entries:
                prev_st = prev_states[path[-1]]
                for si, st in enumerate(self.group_states[gi]):
                    c = cost + st.internal_cost + _group_transition(
                        self.target, self.weights, prev_st, st)
                    expanded.append((c, path + (si,)))
            expanded.sort(key=lambda e: (e[0], e[1]))
            entries = expanded[:beam]
        return min(entries, key=lambda e: (e[0], e[1]))[1]


# ---------------------------------------------------------------------------
# 求解器(全部作用在组合态空间: 硬约束按构造满足, LS/SA 无法逃出可行域)
# / Solvers (ALL operate on the composite-state space: hard constraints hold by
#   construction, so local search / annealing can never leave the feasible set)
# ---------------------------------------------------------------------------
def solve_group_beam(problem: _Problem, beam: int = 6) -> tuple[tuple[int, ...], float]:
    """组态束搜索解(组合态下标向量 + 可分解代价)
    / Group-beam solution (composite-state pick vector + decomposable cost)."""
    if not _BEAM_MIN <= int(beam) <= _BEAM_MAX:
        raise ValueError(f"beam must be in [{_BEAM_MIN}, {_BEAM_MAX}], got {beam}")
    pick_vec = problem.beam_pick_vec(int(beam))
    return pick_vec, problem.decomposable_cost(pick_vec)


def solve_local_search(problem: _Problem, init=None) -> tuple[tuple[int, ...], float]:
    """首改进爬山(组合态空间, 全目标含难度项) / First-improvement hill climbing
    over composite states under the FULL objective (incl. the global difficulty
    term). Deterministic scan order; bounded budget."""
    cur = tuple(init) if init is not None else problem.beam_pick_vec(min(8, _BEAM_MAX))
    cur_val = problem.full_objective_pickvec(cur)
    evals = 0
    for _ in range(_LS_MAX_SWEEPS):
        improved = False
        for gi in range(len(problem.groups)):
            base_k = cur[gi]
            for k in range(len(problem.group_states[gi])):
                if k == base_k:
                    continue
                trial = cur[:gi] + (k,) + cur[gi + 1:]
                v = problem.full_objective_pickvec(trial)
                evals += 1
                if v < cur_val - 1e-12:  # 首改进即接受(确定性扫描序) / first-improvement, deterministic scan
                    cur, cur_val = trial, v
                    improved = True
                    break
            if evals > _LS_MAX_EVALS:
                return cur, cur_val
        if not improved:
            break
    return cur, cur_val


def solve_anneal(problem: _Problem, init=None, seed: int = _ANNEAL_SEED_DEFAULT) -> tuple[tuple[int, ...], float]:
    """固定种子模拟退火(组合态空间, 全目标) / Fixed-seed simulated annealing over
    composite states under the full objective; returns the best-ever solution
    (deterministic given seed)."""
    rng = np.random.default_rng(seed)
    cur = tuple(init) if init is not None else problem.beam_pick_vec(min(8, _BEAM_MAX))
    cur_val = problem.full_objective_pickvec(cur)
    best, best_val = cur, cur_val
    steps = min(_SA_MAX_STEPS, max(1, _SA_STEP_FACTOR * len(problem.groups)))
    t = _SA_T0
    sizes = [len(states) for states in problem.group_states]
    for _ in range(steps):
        gi = int(rng.integers(len(sizes)))
        choices = [k for k in range(sizes[gi]) if k != cur[gi]]
        if not choices:
            continue
        k = choices[int(rng.integers(len(choices)))]
        trial = cur[:gi] + (k,) + cur[gi + 1:]
        v = problem.full_objective_pickvec(trial)
        delta = v - cur_val
        if delta <= 0.0 or rng.random() < float(np.exp(-delta / t)):
            cur, cur_val = trial, v
            if cur_val < best_val - 1e-12:
                best, best_val = cur, cur_val
        t *= _SA_COOLING
    return best, best_val


# ---------------------------------------------------------------------------
# 指标 / Metrics (explicit definitions)
# ---------------------------------------------------------------------------
def difficulty_score(target: str, records, groups, states) -> float:
    """启发式难度估计 0..10 — 未经专业演奏者验证, 仅用于排序与偏离代价
    / HEURISTIC difficulty estimate 0..10 — never player-validated; used only
    for ranking and the deviation term. Components (each clamped to [0,1]):
      0.30 mean normalized fingering unary; 0.15 high-position ratio;
      0.15 span/position usage; 0.15 voice-crossing rate; 0.15 leap rate
      (rank-matched |Δmidi| > 7); 0.10 onset density.
    """
    n = len(states)
    if n == 0:
        return 0.0
    spec = get_spec(target)
    mean_unary = min(1.0, sum(s.unary for s in states) / n / _DIFF_UNARY_NORM)

    if target == "piano":
        high = sum(1 for s in states if s.octave_shift != 0) / n
        spans: list[float] = []
        for g in groups:
            for hand in ("L", "R"):
                midis = [states[i].midi for i in range(g.start, g.end) if states[i].hand == hand]
                if len(midis) >= 2:
                    spans.append((max(midis) - min(midis)) / (spec.hand_span or 14))
        usage = min(1.0, (sum(spans) / len(spans)) if spans else 0.0)
    else:
        reach = {s.name: s.reach for s in spec.strings}
        if target == "guitar":
            high = sum(1 for s in states if s.offset > 7) / n
            usage = min(1.0, sum(min(1.0, s.offset / reach[spec.strings[s.string_index].name])
                                 for s in states) / n)
        else:  # violin
            high = sum(1 for s in states if s.position >= 4) / n
            usage = min(1.0, sum(min(1.0, s.offset / reach[spec.strings[s.string_index].name])
                                 for s in states if not s.null_state) / n)

    pairs = total_pairs = 0
    for g in groups:
        for a in range(g.start, g.end):
            for b in range(a + 1, g.end):
                total_pairs += 1
                if records[a].midi < records[b].midi and states[a].midi > states[b].midi:
                    pairs += 1
    cross_rate = pairs / total_pairs if total_pairs else 0.0

    leaps = moves = 0
    for g0, g1 in zip(groups, groups[1:]):
        la, lb = g1.start - g0.start, g1.end - g1.start
        for r in range(lb):
            moves += 1
            if abs(states[g1.start + r].midi - states[g0.start + min(r, la - 1)].midi) > LEAP_SEMITONES:
                leaps += 1
    leap_rate = leaps / moves if moves else 0.0

    span_beats = max((r.onset + r.dur for r in records), default=1.0) or 1.0
    density = min(1.0, (n / span_beats) / _DIFF_DENSITY_NORM)

    score = (0.30 * mean_unary + 0.15 * high + 0.15 * usage
             + 0.15 * cross_rate + 0.15 * leap_rate + 0.10 * density) * 10.0
    return float(min(10.0, max(0.0, score)))


def compute_metrics(problem: _Problem, states: list[Fingering],
                    raw_notes: list[dict]) -> dict:
    """显式定义的指标向量(含违规清单) / Explicit metric vector (+ violation records)."""
    spec = problem.spec
    records, groups = problem.records, problem.groups
    n = len(states)

    melody_total = melody_kept = 0
    for g in groups:
        for j, is_mel in enumerate(g.melody):
            if is_mel:
                melody_total += 1
                if states[g.start + j].octave_shift == 0:
                    melody_kept += 1
    melody_fidelity = melody_kept / melody_total if melody_total else 1.0

    # 和声保真: 音级内容(构造性不变, 仍如实计算) + 音区角色(低音仍最低/高音仍最高)
    # / Harmony fidelity: pitch-class content (invariant by construction, computed
    #   honestly anyway) + register roles (bass stays lowest, soprano stays highest).
    role_ok = groups_ok = 0
    for g in groups:
        idxs = list(range(g.start, g.end))
        orig = [records[i].midi for i in idxs]
        arr = [states[i].midi for i in idxs]
        if sorted(m % 12 for m in orig) == sorted(a % 12 for a in arr):
            bass_idx = min(range(len(orig)), key=lambda j: (orig[j], j))
            sop_idx = max(range(len(orig)), key=lambda j: (orig[j], j))
            if arr[bass_idx] == min(arr) and arr[sop_idx] == max(arr):
                role_ok += 1
        groups_ok += 1
    harmony_fidelity = role_ok / groups_ok if groups_ok else 1.0

    # 节奏保真(输出 vs 原始输入) / rhythm fidelity (output vs raw input)
    rhythm_ok = sum(1 for rec in records
                    if float(raw_notes[rec.input_index]["onset_beats"]) == rec.onset
                    and float(raw_notes[rec.input_index]["dur_beats"]) == rec.dur)
    pitch_ok = sum(1 for rec, st in zip(records, states) if rec.midi == st.midi)

    smooth = moves = 0
    for g0, g1 in zip(groups, groups[1:]):
        la, lb = g1.start - g0.start, g1.end - g1.start
        for r in range(lb):
            smooth += abs(states[g1.start + r].midi - states[g0.start + min(r, la - 1)].midi)
            moves += 1

    raw_unary = sum(s.unary for s in states)
    raw_trans = 0.0
    for i in range(1, n):
        so = records[i].onset == records[i - 1].onset
        raw_trans += transition_cost(problem.target, states[i - 1], states[i], so)

    crossings = 0
    for g in groups:
        for a in range(g.start, g.end):
            for b in range(a + 1, g.end):
                if records[a].midi < records[b].midi and states[a].midi > states[b].midi:
                    crossings += 1

    return {
        "melody_fidelity": round(melody_fidelity, 6),
        "harmony_fidelity": round(harmony_fidelity, 6),
        "pitch_ratio": round(pitch_ok / n, 6),
        "rhythm_ratio": round(rhythm_ok / n, 6),
        "continuity_semitones": round(smooth / moves, 6) if moves else 0.0,
        "voice_crossings": crossings,
        "playability_cost": round(raw_unary + raw_trans, 6),
        "difficulty_score_heuristic": round(
            difficulty_score(problem.target, records, groups, states), 4),
    }


def collect_violations(problem: _Problem, states: list[Fingering]) -> list[dict]:
    """权威违规清单: 组态回退 + 复音超限 + 空态 + audit_group 复核 + 音域复检
    / Authoritative violation list: fallback groups + polyphony excess + null
    states + post-solve audit_group + an explicit range recheck."""
    records, groups, spec = problem.records, problem.groups, problem.spec
    onsets = [r.onset for r in records]
    flags = audit_group(problem.target, states, onsets)
    out: list[dict] = []
    for g in group_state_fallbacks(problem):
        for i in g:
            out.append({"index": i, "reason": "constraint_infeasible_group"})
    for g in groups:
        if (g.end - g.start) > spec.max_polyphony:
            for i in range(g.start, g.end):
                out.append({"index": i, "reason": "polyphony_exceeded"})
    for i, st in enumerate(states):
        if st.null_state:
            out.append({"index": i, "reason": "no_feasible_fingering"})
        elif not (spec.midi_low <= st.midi <= spec.midi_high):
            # 音域复检: 构造上不应发生, 但作为音乐学一致性硬检如实保留
            # / Range recheck: impossible by construction; kept as an honest
            #   musicology-consistency hard check (any hit must be a violation).
            out.append({"index": i, "reason": "range_exceeded"})
    for i, reason in sorted(flags.items()):
        out.append({"index": i, "reason": reason})
    # 去重(同音同因只记一次, 顺序稳定) / dedupe (index, reason), stable order
    seen: set[tuple[int, str]] = set()
    uniq: list[dict] = []
    for v in out:
        key = (v["index"], v["reason"])
        if key not in seen:
            seen.add(key)
            uniq.append(v)
    return uniq


def group_state_fallbacks(problem: _Problem) -> list[list[int]]:
    """回退组合态覆盖的音(硬约束按构造不可满足的组) / Notes covered by fallback
    composite states (groups whose hard constraints are unsatisfiable)."""
    out: list[list[int]] = []
    for g, sts in zip(problem.groups, problem.group_states):
        if any(st.infeasible_group for st in sts):
            out.append(list(range(g.start, g.end)))
    return out


# ---------------------------------------------------------------------------
# 结果装配 / Result assembly
# ---------------------------------------------------------------------------
PROVENANCE_VALUES = ("kept", "transposed", "reassigned", "revoiced")


def provenance_of(records, states, layers, melody_flags) -> list[str]:
    """逐音修改来源(显式定义) / Per-note modification source (explicit definitions):
      - transposed:  旋律音被整八度移位 / melody voice note shifted by whole octaves;
      - revoiced:    非旋律音被整八度移位(和声再配置) / non-melody note shifted (re-registration);
      - reassigned:  音高未变但弦/品/手与该音"规范首选指法"不同 / pitch unchanged but
                     the chosen string/fret/hand differs from the canonical cheapest
                     in-register candidate (playability-driven reassignment);
      - kept:        其余(音高与乐器分配均保持) / everything preserved.
    """
    prov: list[str] = []
    for rec, st, is_mel, layer in zip(records, states, melody_flags, layers):
        if st.null_state:
            prov.append("kept")  # 空态无有效修改; 违规另行记录 / null state; violation recorded separately
            continue
        if st.octave_shift != 0:
            prov.append("transposed" if is_mel else "revoiced")
            continue
        in_register = [c for c in layer if c.octave_shift == 0]
        if in_register:
            best = min(in_register, key=lambda c: c.unary)
            same = (st.string_index == best.string_index and st.offset == best.offset
                    and st.hand == best.hand)
            prov.append("kept" if same else "reassigned")
        else:
            prov.append("kept")
    return prov


@dataclass
class MOArrangeResult:
    """多目标编配结果(单候选) / Multi-objective arrangement result (one candidate)."""

    target: str
    solver: str
    profile: str
    beam: int
    seed: int
    weights: ArrangeWeights
    notes: list[dict]
    metrics: dict
    violations: list[dict]
    total_objective: float
    solve_time_ms: float
    original_notes: list[dict] = field(repr=False, default_factory=list)
    states: list = field(repr=False, default_factory=list)  # tuple[Fingering] 快照 / fingering snapshot

    @property
    def n_violations(self) -> int:
        return len(self.violations)

    def to_dict(self) -> dict:
        """JSON 形态(浮点 6 位小数, 字节级可比; 状态快照不进 JSON)
        / JSON shape (6-decimal floats, byte-stable; snapshots stay in memory)."""
        return {
            "engine": ENGINE_ID,
            "arrangement_version": ARRANGEMENT_VERSION,
            "fingering_engine": _FINGERING_ENGINE_ID,
            "target": self.target,
            "solver": self.solver,
            "profile": self.profile,
            "beam": self.beam,
            "seed": self.seed,
            "weights": {k: (v if isinstance(v, bool) else round(v, 6)) if isinstance(v, float) else v
                        for k, v in vars(self.weights).items()},
            "n_notes": len(self.notes),
            "n_violations": self.n_violations,
            "violations": self.violations,
            "total_objective": round(self.total_objective, 6),
            "solve_time_ms": round(self.solve_time_ms, 3),
            "metrics": self.metrics,
            "notes": self.notes,
        }


def _assemble(problem: _Problem, states: list[Fingering], total: float,
              solver: str, profile: str, beam: int, seed: int,
              t0: float, raw_notes: list[dict]) -> MOArrangeResult:
    """装配结果: 逐音标注 + 指标 + 违规 / Assemble: per-note annotation + metrics + violations."""
    metrics = compute_metrics(problem, states, raw_notes)
    violations = collect_violations(problem, states)
    prov = provenance_of(problem.records, states, problem.layers, problem.melody_flags())
    notes: list[dict] = []
    for i, (rec, st) in enumerate(zip(problem.records, states)):
        note_violations = [v["reason"] for v in violations if v["index"] == i]
        notes.append({
            "index": i,
            "input_index": rec.input_index,
            "midi_original": rec.midi,
            "midi_arranged": st.midi,
            "pitch_name": pitch_name(st.midi) if not st.null_state else None,
            "octave_shift": st.octave_shift,
            "onset_beats": rec.onset,
            "dur_beats": rec.dur,
            "provenance": prov[i],
            "violations": note_violations,
            "unplayable": bool(st.null_state) or bool(note_violations),
            "fingering": None if st.null_state else st.annotation(problem.target),
        })
    return MOArrangeResult(
        target=problem.target, solver=solver, profile=profile, beam=beam, seed=seed,
        weights=problem.weights, notes=notes, metrics=metrics, violations=violations,
        total_objective=round(float(total), 6),
        solve_time_ms=(time.perf_counter() - t0) * 1000.0,
        original_notes=[dict(r) for r in raw_notes],
        states=tuple(states),
    )


def _refine(problem: _Problem, solver: str, seed: int,
            beam: int = 8) -> tuple[tuple[int, ...], float]:
    """组态束搜索为基础: group_beam 只跑束搜索; local_search/anneal 从束解出
    发在组合态空间内以全目标(含不可分解的难度项)精化 — 组合态硬约束按构造
    满足, 精化永不引入硬违规。
    / Group-beam first: "group_beam" returns the pure beam solution; the other
    solvers refine it WITHIN the composite-state space under the FULL objective
    (incl. the non-decomposable difficulty term) — composite states satisfy the
    hard constraints by construction, so refinement never introduces one."""
    pick_vec, decomposable = solve_group_beam(problem, beam=beam)
    if solver == "local_search":
        return solve_local_search(problem, init=pick_vec)
    if solver == "anneal":
        return solve_anneal(problem, init=pick_vec, seed=seed)
    return pick_vec, decomposable


def arrange_multi_objective(musicir_notes: list[dict], target: str,
                            solver: str = "group_beam",
                            profile: str = "balanced",
                            weights: ArrangeWeights | None = None,
                            beam: int = 8,
                            seed: int = _ANNEAL_SEED_DEFAULT,
                            difficulty_level: float | None = None,
                            raw_notes: list[dict] | None = None) -> MOArrangeResult:
    """多目标编配主入口 / Main multi-objective arrangement entry point.

    profile: "balanced" | "melody" | "playability" | "difficulty"; weights 显式
    给定时覆盖档案; difficulty_level 覆盖 target_difficulty。
    profile selects a frozen weight profile; explicit `weights` override it;
    difficulty_level overrides target_difficulty.
    """
    if solver not in SOLVERS:
        raise ValueError(f"unknown solver {solver!r}; expected one of {SOLVERS}")
    if profile == "balanced":
        w = ArrangeWeights()
    elif profile in WEIGHT_PROFILES:
        w = WEIGHT_PROFILES[profile]
    else:
        raise ValueError(f"unknown profile {profile!r}; expected one of "
                         f"['balanced'] + {sorted(WEIGHT_PROFILES)}")
    if weights is not None:
        w = weights
    if difficulty_level is not None:
        w = replace(w, target_difficulty=float(difficulty_level))
    if raw_notes is None:
        raw_notes = musicir_notes

    t0 = time.perf_counter()
    problem = _Problem(musicir_notes, target, w)
    pick_vec, _ = _refine(problem, solver, seed, beam=beam)
    states = problem.states_of(pick_vec)
    # 总目标以全目标函数复核(与求解器内部路径同一语义) / Re-evaluate the FULL
    # objective so the reported number has one authoritative semantics.
    total = problem.full_objective_pickvec(pick_vec)
    return _assemble(problem, states, total, solver, profile if weights is None else "custom",
                     beam, seed, t0, raw_notes)


# ---------------------------------------------------------------------------
# Pareto 输出 / Pareto candidates
# ---------------------------------------------------------------------------
_DOMINANCE_KEYS = ("melody_fidelity", "harmony_fidelity", "playability_cost",
                   "difficulty_dev", "continuity_semitones", "n_violations")


def _difficulty_dev(res: MOArrangeResult) -> float:
    return abs(res.metrics["difficulty_score_heuristic"] - res.weights.target_difficulty)


def _dominates(a_metrics: dict, b_metrics: dict) -> bool:
    """a 是否支配 b(全维不劣且至少一维严格优; 越小越好项取负)
    / Whether candidate a dominates b (no dimension worse, at least one strictly
    better; lower-is-better dimensions are negated)."""
    better = False
    for key in _DOMINANCE_KEYS:
        av, bv = a_metrics[key], b_metrics[key]
        if key in ("playability_cost", "difficulty_dev", "continuity_semitones"):
            av, bv = -av, -bv
        if av < bv:
            return False
        if av > bv:
            better = True
    return better


@dataclass
class ParetoResult:
    """Pareto 候选集(三方向 + 差异度 + 支配分析) / Pareto candidate set
    (three directions + pairwise distinctness + dominance analysis)."""

    target: str
    candidates: list[MOArrangeResult]        # 顺序 = DIRECTIONS / ordered as DIRECTIONS
    distinctness: dict[str, float]           # "melody|playability" -> 差异音比例 / fraction of differing notes
    nondominated: dict[str, bool]            # 方向 -> 是否非被支配 / direction -> non-dominated flag

    def to_dict(self) -> dict:
        return {
            "engine": ENGINE_ID,
            "arrangement_version": ARRANGEMENT_VERSION,
            "target": self.target,
            "directions": list(DIRECTIONS),
            "candidates": [c.to_dict() for c in self.candidates],
            "distinctness": {k: round(v, 6) for k, v in self.distinctness.items()},
            "nondominated": dict(self.nondominated),
            "note": "三个方向候选各自最优自身目标; 不宣称单一全局最优 "
                    "(no single global optimum is claimed)",
        }


def _distinctness(a: MOArrangeResult, b: MOArrangeResult) -> float:
    """两候选的差异度: 指法安置不同的音比例 / Fraction of notes whose placement
    (midi + string/fret/hand) differs between two candidates."""
    diff = 0
    for na, nb in zip(a.notes, b.notes):
        fa, fb = na["fingering"], nb["fingering"]
        if na["midi_arranged"] != nb["midi_arranged"] or fa != fb:
            diff += 1
    return diff / len(a.notes) if a.notes else 0.0


def arrange_pareto(musicir_notes: list[dict], target: str,
                   difficulty_level: float | None = None) -> ParetoResult:
    """三方向 Pareto 候选 / Produce the three-direction Pareto candidate set."""
    candidates: list[MOArrangeResult] = []
    for direction in DIRECTIONS:
        res = arrange_multi_objective(
            musicir_notes, target, solver="group_beam", profile=direction,
            difficulty_level=difficulty_level, raw_notes=musicir_notes)
        # 难度档需要全目标(含难度项)精化 / the difficulty profile needs full-objective refinement
        if direction == "difficulty":
            res = arrange_multi_objective(
                musicir_notes, target, solver="local_search", profile=direction,
                difficulty_level=difficulty_level, raw_notes=musicir_notes)
        candidates.append(res)

    metric_dicts = []
    for res, direction in zip(candidates, DIRECTIONS):
        md = dict(res.metrics)
        md["n_violations"] = res.n_violations
        md["difficulty_dev"] = round(_difficulty_dev(res), 6)
        metric_dicts.append(md)

    distinctness: dict[str, float] = {}
    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            key = f"{DIRECTIONS[i]}|{DIRECTIONS[j]}"
            distinctness[key] = _distinctness(candidates[i], candidates[j])

    nondominated = {d: True for d in DIRECTIONS}
    for i, di in enumerate(DIRECTIONS):
        for j, dj in enumerate(DIRECTIONS):
            if i != j and _dominates(metric_dicts[j], metric_dicts[i]):
                nondominated[di] = False

    return ParetoResult(target=target, candidates=candidates,
                        distinctness=distinctness, nondominated=nondominated)
