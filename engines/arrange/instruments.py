"""ViolinSense-Arrange: instrument constraint data & fingering cost models (V1.0 H).

EN: Static per-instrument constraint tables (compass, strings, polyphony, hand
    span) plus the fingering cost model consumed by engines/arrange/arranger.py.
    Design invariants:
      - Pure numpy + stdlib, no I/O, no RNG, no global mutable state: identical
        inputs always produce identical candidates/costs (deterministic by
        construction).
      - Candidates are generated in a canonical order (sorted by
        (|octave_shift|, octave_shift, string_index/hand)) so tie-breaking is
        stable across runs and identical across the three solver baselines
        (greedy/dp/beam share the same candidate lists and cost functions).
      - All costs are unitless ordering heuristics: they rank fingerings, they
        do NOT estimate milliseconds/force. The weights below are the frozen
        knobs of the multi-objective trade-off (score fidelity vs playability);
        freezing them here is what makes the greedy/dp/beam comparison in
        benchmarks/arrange_baselines.json meaningful.
    Modeling approximations (honest boundaries, all documented where used):
      - Violin "position" is approximated as semitones_above_open // 7 + 1
        (one position ~ a fifth of fingerboard travel per string).
      - Violin double stops require adjacent strings with a hand frame of
        <= 7 semitones; lower note on the lower string. Non-adjacent-string
        double stops (which drag a middle string) are treated unplayable.
      - Guitar barre cost applies to melodic same-fret motion; chord frames
        use a fretted-span <= 5 frets rule instead.
      - Piano hands: span <= 14 semitones per hand, exact L/R partition search
        for chord groups (<= 2^10 assignments), preferred hand by keyboard
        geography (>= middle C -> right).
    Consumers: engines/arrange/arranger.py, backend/app/api/arrange.py,
    benchmarks/arrange_baselines.py.

ZH: 乐器约束数据与指法成本模型(V1.0 工作流 H), 供 engines/arrange/arranger.py
    消费。设计不变量:
      - 纯 numpy + 标准库, 无 I/O、无随机源、无可变全局态: 同输入必得同输出;
      - 候选按 (|八度移位|, 移位, 弦序号/手) 规范排序生成, 平局裁决跨运行稳定,
        且三种求解基线(greedy/dp/beam)共享同一份候选与代价函数;
      - 所有代价均为无量纲排序启发值, 只用于指法择优, 不估计毫秒/力度;
        下列权重即多目标权衡(乐谱保真 vs 可演奏性)的冻结旋钮, 冻结于此
        才能使 benchmarks/arrange_baselines.json 的三方法对照有意义。
    建模近似(诚实边界, 均在使用处注明):
      - 小提琴"把位"近似为 半音数//7 + 1(一把位约等于弦上五度的行程);
      - 小提琴双音要求相邻弦且手框架 <= 7 半音, 低音在低弦; 跨中间弦的
        非相邻双音按不可演奏处理;
      - 吉他横按代价用于旋律同品移动; 和弦框架改用 按品跨度 <= 5 品规则;
      - 钢琴: 单手跨度 <= 14 半音, 和弦组做精确 L/R 分配枚举(<= 2^10),
        按键盘地理给定常用手(>= 中央 C 归右手)。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations

import numpy as np

ENGINE_ID = "engines.arrange.instruments.v1"

# ---------------------------------------------------------------------------
# 多目标权重(冻结) / Frozen multi-objective weights (unitless)
# ---------------------------------------------------------------------------
# 每移一个八度的保真代价: 保真与可演奏性权衡的主旋钮
# Fidelity cost per octave of transposition: the main fidelity-vs-playability knob.
W_OCTAVE = 6.0
# 不可演奏罚项: 大到使求解器优先避开, 又保持 DP 数值有界
# Playability violation penalty: large enough that solvers avoid it, finite so DP stays bounded.
W_PLAYABLE = 50.0
# 钢琴非常用手的代价 / Piano non-preferred-hand cost (keyboard geography prior).
W_HAND_PRIOR = 0.25
# >= 该 MIDI 归右手(中央 C=60), 其余归左手 / >= this MIDI prefers right hand (middle C=60).
PREFERRED_HAND_THRESHOLD = 60

# 输入硬上限(防御性; API 层另有更严上限) / Defensive input cap (API layer is stricter).
MAX_NOTES_ENGINE = 5000


@dataclass(frozen=True)
class StringSpec:
    """单弦定义: 空弦音高与可达半音上限 / One string: open MIDI pitch + reachable semitones above it."""

    name: str
    open_midi: int
    reach: int  # 该弦最高可按的半音数(相对空弦) / max semitones above open on this string


@dataclass(frozen=True)
class InstrumentSpec:
    """乐器约束表 / Per-instrument constraint table.

    midi_low/midi_high 为名义音域(品牌约定, 如小提琴 G3-A7); 实际可达性
    由 strings 的 open_midi+reach 决定, 名义音域内全部可达(已验证覆盖)。
    midi_low/midi_high is the nominal compass; actual reachability is decided
    by strings' open_midi+reach (full nominal coverage is asserted in tests).
    """

    name: str
    midi_low: int
    midi_high: int
    strings: tuple[StringSpec, ...] = ()
    max_polyphony: int = 1  # 同时发音上限 / max simultaneous notes
    hand_span: int | None = None  # 仅钢琴: 单手最大跨度(半音) / piano only: max hand span
    max_fret: int | None = None  # 仅吉他 / guitar only


INSTRUMENTS: dict[str, InstrumentSpec] = {
    # 小提琴 G3-A7; 四弦 G3 D4 A4 E5; 高把位延伸集中在 E 弦(至 A7)
    # Violin G3-A7; strings G3 D4 A4 E5; high-position reach concentrated on the E string.
    "violin": InstrumentSpec(
        name="violin",
        midi_low=55,
        midi_high=115,
        strings=(
            StringSpec("G", 55, 24),
            StringSpec("D", 62, 26),
            StringSpec("A", 69, 28),
            StringSpec("E", 76, 39),
        ),
        max_polyphony=2,
    ),
    # 钢琴 A0-C8; 双手, 单手跨度 <= 14 半音; 复音上限 10(双手各 5 指)
    # Piano A0-C8; two hands, span <= 14 semitones each; polyphony 10 (5 fingers per hand).
    "piano": InstrumentSpec(
        name="piano",
        midi_low=21,
        midi_high=108,
        max_polyphony=10,
        hand_span=14,
    ),
    # 吉他 E2-C6; 六弦 E2 A2 D3 G3 B3 E4; 20 品(高音 E 弦第 20 品 = C6)
    # Guitar E2-C6; strings E2 A2 D3 G3 B3 E4; 20 frets (20th fret on high E = C6).
    "guitar": InstrumentSpec(
        name="guitar",
        midi_low=40,
        midi_high=84,
        strings=(
            StringSpec("E2", 40, 20),
            StringSpec("A2", 45, 20),
            StringSpec("D3", 50, 20),
            StringSpec("G3", 55, 20),
            StringSpec("B3", 59, 20),
            StringSpec("E4", 64, 20),
        ),
        max_polyphony=6,
        max_fret=20,
    ),
}

_TARGETS = tuple(INSTRUMENTS)


def get_spec(target: str) -> InstrumentSpec:
    """取乐器约束表; 未知乐器抛错 / Return the constraint table; unknown target raises."""
    spec = INSTRUMENTS.get(target)
    if spec is None:
        raise ValueError(f"unknown target instrument {target!r}; expected one of {_TARGETS}")
    return spec


_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def pitch_name(midi: int) -> str:
    """MIDI -> 音名(69 -> A4), 与 musicir.models.midi_to_pitch_name 同约定
    / MIDI -> pitch name (69 -> A4), same convention as musicir.models.

    本地实现以保持引擎零依赖(可独立于 musicir/IR 栈在纯 numpy 环境运行)
    / Kept local so the engine stays dependency-free (usable without the
    musicir IR stack in pure-numpy contexts).
    """
    return f"{_NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


def validate_midi(midi: int) -> int:
    """校验 MIDI 域(0..127), 非整数直接抛错 / Validate MIDI range 0..127; non-integral raises."""
    if isinstance(midi, bool) or not isinstance(midi, (int, np.integer)):
        if isinstance(midi, float) and float(midi).is_integer():
            midi = int(midi)
        else:
            raise ValueError(f"midi must be an integer, got {midi!r}")
    midi = int(midi)
    if not 0 <= midi <= 127:
        raise ValueError(f"midi out of MIDI range 0..127: {midi}")
    return midi


@dataclass(frozen=True)
class Fingering:
    """一个可演奏方案(音八度移位 + 弦/品/手) / One feasible placement (octave shift + string/fret/hand).

    string_index: 弦序号(0=最低弦); 钢琴为 -1 / string index (0 = lowest); -1 for piano.
    offset:       小提琴=离空弦半音数; 吉他=品号; 钢琴=0
                  / violin: semitones above open; guitar: fret; piano: 0.
    hand:         钢琴 "L"/"R"; 其余为 "" / piano "L"/"R"; empty otherwise.
    unary:        该方案的自身代价(不含转移项) / static unary cost (transitions excluded).
    """

    octave_shift: int
    midi: int
    string_index: int
    hand: str
    offset: int
    position: int
    open: bool
    finger: int  # 吉他 0(空弦)/1..4; 小提琴/钢琴 -1 → JSON null / guitar 0..4; -1 -> JSON null
    unary: float
    null_state: bool = False  # 防御性"无可行指法"占位态 / defensive placeholder for infeasible notes

    def annotation(self, target: str) -> dict:
        """转成端点输出的指法标注(按乐器字段) / Instrument-specific fingering annotation dict."""
        if self.null_state:
            return {}
        spec = get_spec(target)
        if target == "piano":
            return {"hand": self.hand}
        if target == "violin":
            return {
                "string_name": spec.strings[self.string_index].name,
                "string_index": self.string_index,
                "semitones_above_open": self.offset,
                "position": self.position,
                "open": self.open,
            }
        # guitar / 吉他
        return {
            "string_name": spec.strings[self.string_index].name,
            "string_index": self.string_index,
            "fret": self.offset,
            "finger": self.finger,
        }


# ---------------------------------------------------------------------------
# 候选生成 / Candidate generation
# ---------------------------------------------------------------------------
def octave_shifts(midi: int, spec: InstrumentSpec) -> list[int]:
    """所有能把音折入音域的八度移位, 按 (|k|, k) 规范排序
    / All octave shifts folding the pitch into range, canonically ordered by (|k|, k)."""
    kmin = math.ceil((spec.midi_low - midi) / 12.0)
    kmax = math.floor((spec.midi_high - midi) / 12.0)
    return sorted(range(kmin, kmax + 1), key=lambda k: (abs(k), k))


def build_candidates(midi: int, target: str) -> list[Fingering]:
    """枚举一个音在目标乐器上的全部可行指法(含八度移位), 规范排序
    / Enumerate every feasible fingering (incl. octave shifts) for one pitch, canonically ordered.

    返回列表永不为空(只要八度折入成功), 否则为空表 → 上层按不可演奏处理
    / The list is non-empty whenever octave folding succeeds; an empty list
    (defensive only) is treated upstream as an unplayable note.
    """
    spec = get_spec(target)
    midi = validate_midi(midi)
    out: list[Fingering] = []
    for k in octave_shifts(midi, spec):
        folded = midi + 12 * k
        if target == "piano":
            preferred = "R" if folded >= PREFERRED_HAND_THRESHOLD else "L"
            for hand in ("L", "R"):
                prior = 0.0 if hand == preferred else W_HAND_PRIOR
                out.append(Fingering(
                    octave_shift=k, midi=folded, string_index=-1, hand=hand,
                    offset=0, position=0, open=False, finger=-1,
                    unary=W_OCTAVE * abs(k) + prior,
                ))
            continue
        for si, st in enumerate(spec.strings):
            s = folded - st.open_midi
            if not (0 <= s <= st.reach):
                continue
            if target == "violin":
                # 把位近似: 半音数//7 + 1; 空弦略优; 高把位(>=第4把)加罚
                # Position approx: semitones//7 + 1; open strings slightly preferred;
                # high positions (>= 4th) penalized.
                position = s // 7 + 1
                if s == 0:
                    unary = 0.15
                else:
                    unary = 0.10 * s + 0.60 * (s // 7)
                    if s >= 21:
                        unary += 1.5
                out.append(Fingering(
                    octave_shift=k, midi=folded, string_index=si, hand="",
                    offset=s, position=position, open=(s == 0), finger=-1,
                    unary=W_OCTAVE * abs(k) + unary,
                ))
            else:  # guitar / 吉他
                fret = s
                if fret == 0:
                    unary = 0.10
                else:
                    unary = 0.25 * fret
                    if fret > 12:
                        unary += 1.2  # 高把区(>12品)罚 / above 12th fret penalty
                finger = 0 if fret == 0 else ((fret - 1) % 4) + 1
                out.append(Fingering(
                    octave_shift=k, midi=folded, string_index=si, hand="",
                    offset=fret, position=(fret // 5 + 1), open=(fret == 0),
                    finger=finger, unary=W_OCTAVE * abs(k) + unary,
                ))
    # 规范排序: 平局裁决与生成顺序一致(稳定) / canonical order: stable tie-breaking
    out.sort(key=lambda f: (abs(f.octave_shift), f.octave_shift, f.string_index, f.hand))
    return out


# ---------------------------------------------------------------------------
# 转移代价 / Transition cost
# ---------------------------------------------------------------------------
def transition_cost(
    target: str,
    prev: Fingering | None,
    cur: Fingering,
    same_onset: bool,
) -> float:
    """相邻两音的指法移动 + 声部保持 + 可演奏性罚项
    / Fingering movement + voice-keeping + playability penalty between consecutive notes.

    prev 为 None(序列首音或防御性空态)时转移代价为 0。
    prev is None (first note or defensive null state) → transition cost 0.
    """
    if prev is None or prev.null_state or cur.null_state:
        return 0.0
    spec = get_spec(target)

    if target == "violin":
        c = 1.2 * abs(cur.string_index - prev.string_index)  # 换弦 / string crossing
        if cur.string_index == prev.string_index:
            c += 0.5 * abs(cur.offset - prev.offset)  # 同弦换把 / shift along the string
        else:
            c += 0.3 * abs(cur.offset - prev.offset)  # 跨弦手框架移动 / frame move across strings
        if prev.open != cur.open:
            c += 0.3  # 空弦/按弦切换 / open <-> fingered switch
        if cur.string_index == prev.string_index and cur.offset == prev.offset:
            c += 0.1  # 同指法保持(换弓) / held/repeated fingering
        if same_onset:
            # 双音可达性: 必须相邻弦且手框架 <= 7 半音(单弦双音必违例)
            # Double-stop reach: adjacent strings, hand frame <= 7 semitones
            # (same-string pairs necessarily violate).
            if (abs(cur.string_index - prev.string_index) != 1
                    or abs(cur.offset - prev.offset) > 7):
                c += W_PLAYABLE
        return c

    if target == "guitar":
        ds = abs(cur.string_index - prev.string_index)
        df = abs(cur.offset - prev.offset)
        c = 0.8 * ds  # 换弦 / string move
        if ds == 0:
            c += 0.7 * df  # 同弦移品 / same-string fret move
        else:
            c += 0.35 * df  # 跨弦手位移 / cross-string hand move
        if not same_onset:
            # 横按代价只作用于旋律型相邻音(和弦框架另用跨度规则)
            # Barre cost applies to melodic motion only; chord frames use the span rule.
            if ds == 1 and df == 0 and cur.offset > 0:
                c += 1.0  # 小横按(相邻弦同品) / barre (adjacent strings, same fret)
            elif ds >= 2 and df == 0 and cur.offset > 0:
                c += 2.0  # 大横按(跨弦同品) / wide barre
        if same_onset:
            if cur.string_index == prev.string_index:
                c += W_PLAYABLE  # 同弦双音: 物理不可能 / same-string chord note: impossible
            elif prev.offset > 0 and cur.offset > 0 and df > 5:
                c += W_PLAYABLE  # 按品框架 > 5 品 / fretted frame span > 5 frets
        return c

    # piano / 钢琴
    c = 0.0
    if prev.hand != cur.hand:
        c += 1.5  # 换手 / hand switch
        # 手交叉: 左手不低于原右手位置(或反向)加罚
        # Hand crossing: left reaching at/above previous right-hand pitch (and vice versa).
        if prev.hand == "R" and cur.hand == "L" and cur.midi >= prev.midi:
            c += 1.5
        if prev.hand == "L" and cur.hand == "R" and cur.midi <= prev.midi:
            c += 1.5
    else:
        c += 0.05 * abs(cur.midi - prev.midi)  # 同手移动 / leap within one hand
    if same_onset:
        if prev.hand == cur.hand:
            # 同手同拍: 超出跨度即罚(成对精确约束)
            # Same hand on the same onset: span violation charged pairwise (exact for pairs).
            if abs(cur.midi - prev.midi) > (spec.hand_span or 14):
                c += W_PLAYABLE
        else:
            c += 0.5  # 异手同拍协调 / cross-hand coordination
    return c


# ---------------------------------------------------------------------------
# 和弦组审计(求解后逐组复核; 只标记, 不改代价)
# / Chord-group audit (post-solve; flags only, does not modify solver cost).
# ---------------------------------------------------------------------------
def _same_onset_groups(states: list[Fingering], onsets: list[float]) -> list[list[int]]:
    """按 onset 相等切成连续组, 返回每组索引 / Split into contiguous equal-onset groups (indices)."""
    groups: list[list[int]] = []
    start = 0
    for i in range(1, len(onsets) + 1):
        if i == len(onsets) or onsets[i] != onsets[start]:
            groups.append(list(range(start, i)))
            start = i
    return groups


def _span_ok(idxs: list[int], states: list[Fingering], span: int) -> bool:
    """一组同手音是否满足跨度约束 / Whether one hand's subset satisfies the span constraint."""
    midis = [states[i].midi for i in idxs]
    return len(midis) < 2 or (max(midis) - min(midis)) <= span


def audit_group(target: str, states: list[Fingering], onsets: list[float]) -> dict[int, str]:
    """复核每个同拍组的物理可演奏性, 返回 {索引: 原因}
    / Re-audit physical playability of each same-onset group; returns {index: reason}.

    这是可演奏性的权威判据: 求解器代价只含成对项, 组级冲突(如 3 音钢琴簇、
    吉他非相邻同弦冲突)由这里如实捕获并标记 unplayable, 绝不静默丢弃。
    This audit is the authoritative playability source: solver cost contains
    pairwise terms only; group-level conflicts (3-note piano clusters, guitar
    string conflicts between non-adjacent chord notes) are caught here and
    flagged honestly — notes are never dropped silently.
    """
    spec = get_spec(target)
    flags: dict[int, str] = {}
    for group in _same_onset_groups(states, onsets):
        n = len(group)
        if n > spec.max_polyphony:
            for i in group:
                flags.setdefault(i, "polyphony_exceeded")
            continue
        if target == "piano":
            # 精确 L/R 分配枚举(<= 2^10); 任何分配都不行 → 整组不可演奏
            # Exact L/R partition search (<= 2^10); none works -> whole group unplayable.
            span = spec.hand_span or 14
            feasible = any(
                _span_ok([g for g in group if not (mask >> (g - group[0])) & 1], states, span)
                and _span_ok([g for g in group if (mask >> (g - group[0])) & 1], states, span)
                for mask in range(1 << n)
            )
            if not feasible:
                for i in group:
                    flags.setdefault(i, "hand_span_exceeded")
                continue
            # 所选分配的全对复核(相邻对罚项覆盖不到的组合由这里捕获)
            # Chosen-assignment all-pairs recheck (catches combos the pairwise
            # solver penalty cannot see).
            for a, b in combinations(group, 2):
                if states[a].hand == states[b].hand and abs(states[b].midi - states[a].midi) > span:
                    flags.setdefault(b, "hand_span_exceeded")
        elif target == "guitar":
            # 全对复核: 同弦冲突 + 按品框架(不限相邻, 非相邻同弦冲突也要捕获)
            # All-pairs recheck: same-string conflict + fret frame (not only
            # adjacent pairs — non-adjacent same-string conflicts matter too).
            for a, b in combinations(group, 2):
                if states[a].string_index == states[b].string_index:
                    flags.setdefault(b, "string_conflict")
                elif states[a].offset > 0 and states[b].offset > 0 \
                        and abs(states[b].offset - states[a].offset) > 5:
                    flags.setdefault(b, "fret_frame_exceeded")
        else:  # violin / 小提琴
            # 成对存在性: 相邻弦 + 框架 <= 7(与代价罚项同一判据, 带所选指法无关性)
            # Pairwise existence: adjacent strings + frame <= 7, independent of chosen fingering.
            if n == 2:
                p1, p2 = states[group[0]].midi, states[group[1]].midi
                reachable = False
                for si in range(len(spec.strings) - 1):
                    s1 = p1 - spec.strings[si].open_midi
                    s2 = p2 - spec.strings[si + 1].open_midi
                    if 0 <= s1 <= spec.strings[si].reach and 0 <= s2 <= spec.strings[si + 1].reach \
                            and abs(s2 - s1) <= 7:
                        reachable = True
                        break
                if not reachable:
                    flags.setdefault(group[0], "double_stop_unreachable")
                    flags.setdefault(group[1], "double_stop_unreachable")
    return flags


# 冻结权重一并导出, 便于基准脚本引用同一来源
# Re-export frozen weights so the benchmark cites a single source of truth.
FROZEN_WEIGHTS: dict[str, float] = {
    "w_octave": W_OCTAVE,
    "w_playable": W_PLAYABLE,
    "w_hand_prior": W_HAND_PRIOR,
    "preferred_hand_threshold_midi": PREFERRED_HAND_THRESHOLD,
}
