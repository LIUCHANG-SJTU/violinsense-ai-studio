"""VS-Arrange multi-objective engine regression (R5).

锁定 / Locks down:
  - 硬约束: 物理可满足输入下 group_beam/local_search/anneal 违规数 = 0
    (音域/钢琴跨度/吉他同弦与品框架/小提琴双音);
  - 诚实违规: 输入本身不可满足(超复音/钢琴四音跨 28+ 半音)时违规如实记录,
    音符绝不静默丢弃;
  - 显式保真度量: melody/harmony 定义逐值验证(构造性音级保持 + 音区角色);
  - provenance 契约: kept/transposed/reassigned/revoiced 四值显式触发;
  - Pareto 契约: 三方向候选 + 两两差异度 + 非支配标志, 无单一最优宣称;
  - 确定性: 三求解器同输入字节级一致; anneal 固定种子;
  - 局部搜索不变量: 从束解出发只接受改进 → 全目标单调不增;
  - 导出: MIDI(mido 独立复读)/MusicXML(partitura 独立复读)/MusicIR 可追溯
    字段与双 SHA-256;
  - 难度: 启发式分数有界且键名带 heuristic 标签(诚实标注);
  - 向后兼容: 既有 arrange_notes/三基线 API 不变。
  跨验证: benchmarks 的 metrics_core 与引擎 compute_metrics 数值一致。

不 Mock 的部分(真实行为): 全部引擎计算、导出字节、独立库复读。无替身。
Un-mocked (real behavior): all engine computation, export bytes, independent
library reloads. No test doubles.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

FIXTURES = REPO / "backend" / "tests" / "fixtures"

from engines.arrange import arrange_notes  # noqa: E402  (backward-compat surface)
from engines.arrange.arranger import arrange_dp, arrange_greedy  # noqa: E402
from engines.arrange.export import midi_bytes, musicxml_str, to_musicir  # noqa: E402
from engines.arrange.multi_objective import (  # noqa: E402
    ARRANGEMENT_VERSION,
    DIRECTIONS,
    PROVENANCE_VALUES,
    SOLVERS,
    ArrangeWeights,
    _Problem,
    arrange_multi_objective,
    arrange_pareto,
)
from engines.arrange.instruments import get_spec  # noqa: E402
from benchmarks.vs_arrange_benchmark import metrics_core  # noqa: E402


def _load(fname: str) -> list[dict]:
    with open(FIXTURES / fname, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return [dict(e) for part in raw["parts"] for e in part["events"]]


def _note(midi: int, onset: float, dur: float = 1.0) -> dict:
    return {"midi": midi, "onset_beats": onset, "dur_beats": dur}


# 单声部代表输入(民谣/琶音/大跳/创意曲上声部) / monophonic representative inputs
_FOLK = _load("vs_arrange_folk_song.json")
_ARP = _load("vs_arrange_arpeggio_study.json")
_LEAP = _load("vs_arrange_romantic_leaps.json")
_INV = _load("vs_arrange_invention_two_voice.json")
_CHORALE = _load("vs_arrange_hymn_chorale.json")
_DEMO_VIOLIN = _load("ensemble_demo_piece.json")  # violin part first; filtered below


def _demo_violin_part() -> list[dict]:
    with open(FIXTURES / "ensemble_demo_piece.json", "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return [dict(e) for e in raw["parts"][0]["events"]]


# ---------------------------------------------------------------------------
# 硬约束: 可满足输入必须零违规 / Hard constraints: satisfiable inputs must be clean
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("target", ["violin", "piano", "guitar"])
@pytest.mark.parametrize("solver", list(SOLVERS))
def test_hard_constraints_zero_violations_monophonic(target, solver):
    """物理可满足的单声部输入: 三求解器 x 三乐器违规数必须为 0
    / Physically satisfiable monophonic inputs: 0 violations for all three
    solvers across all three instruments (hard constraints by construction)."""
    for notes in (_FOLK, _ARP, _LEAP, _INV):
        res = arrange_multi_objective(notes, target, solver=solver)
        assert res.n_violations == 0, (
            f"{target}/{solver}: unexpected violations "
            f"{[v['reason'] for v in res.violations]}")


def test_hard_constraints_piano_merged_chorale_clean():
    """圣咏四声部合并 → 钢琴(复音上限 10 内): 逐组 L/R 跨度可行且零违规
    / Merged chorale → piano (within polyphony 10): per-group L/R span feasible,
    zero violations."""
    res = arrange_multi_objective(_CHORALE, "piano", solver="group_beam")
    assert res.n_violations == 0, [v["reason"] for v in res.violations]
    spec = get_spec("piano")
    groups = {}
    for n in res.notes:
        groups.setdefault(n["onset_beats"], []).append(n)
    for onset, notes in groups.items():
        for hand in ("L", "R"):
            midis = [n["midi_arranged"] for n in notes
                     if n["fingering"] is not None and n["fingering"]["hand"] == hand]
            assert len(midis) < 2 or max(midis) - min(midis) <= (spec.hand_span or 14)


def test_musicology_range_consistency_extreme_pitches():
    """音乐学一致性: MIDI 0..127 全域折入音域, 越界必触发违规(此处必须为 0)
    / Musicology consistency: the full MIDI 0..127 domain folds into the
    compass; any out-of-range emission would have to appear as a violation
    (and must be 0 here)."""
    for midi in (0, 1, 42, 63, 100, 126, 127):
        res = arrange_multi_objective([_note(midi, 0.0)], "violin", solver="group_beam")
        spec = get_spec("violin")
        arranged = res.notes[0]["midi_arranged"]
        assert spec.midi_low <= arranged <= spec.midi_high
        assert res.n_violations == 0
        assert res.notes[0]["unplayable"] is False


# ---------------------------------------------------------------------------
# 诚实违规 / Honest violations
# ---------------------------------------------------------------------------
def test_polyphony_exceeded_recorded_not_dropped():
    """小提琴同拍 11 音簇: 超复音上限违规如实记录, 11 音全部保留输出
    / Violin 11-note same-onset cluster: polyphony violations recorded honestly,
    all 11 notes kept in the output (never dropped)."""
    notes = [_note(60 + i, 0.0, 1.0) for i in range(11)]
    res = arrange_multi_objective(notes, "violin", solver="group_beam")
    assert res.n_violations >= 11
    assert any(v["reason"] == "polyphony_exceeded" for v in res.violations)
    assert len(res.notes) == 11
    assert all(n["unplayable"] for n in res.notes)


def test_piano_soft_mode_records_audit_violations():
    """软约束模式(hard_constraints=False): 钢琴同拍 {21,50,79} 两手无法分配
    → audit_group 如实记 hand_span_exceeded, 音符保留
    / Soft-constraint mode (hard_constraints=False): piano same-onset {21,50,79}
    cannot be split across two hands → audit_group honestly records
    hand_span_exceeded; notes kept."""
    notes = [_note(m, 0.0, 1.0) for m in (21, 50, 79)]
    w = ArrangeWeights(hard_constraints=False)
    res = arrange_multi_objective(notes, "piano", solver="group_beam", weights=w)
    assert res.n_violations >= 1
    assert any(v["reason"] == "hand_span_exceeded" for v in res.violations)
    assert len(res.notes) == 3
    assert all(n["unplayable"] for n in res.notes)


def test_guitar_unison_cluster_reports_fallback_violations():
    """吉他同拍 6 个同音(60): 6 弦各音必须异弦且按品框架 <= 5 品 → 构造上无解
    → 回退组合态 + 如实违规; 音符不丢弃
    / Guitar 6 same-pitch unisons (60) on one onset: every placement needs six
    distinct strings inside a 5-fret frame — provably unsatisfiable → fallback
    composite states + honest violations; notes never dropped."""
    notes = [_note(60, 0.0, 1.0)] * 6
    res = arrange_multi_objective(notes, "guitar", solver="group_beam")
    assert res.n_violations >= 6
    assert any(v["reason"] == "constraint_infeasible_group" for v in res.violations)
    assert len(res.notes) == 6


def test_guitar_chord_strings_distinct_and_frame_ok():
    """吉他和弦: 同拍音弦位两两不同, 按品框架 <= 5 品, 零违规
    / Guitar chord: distinct strings per same-onset note, fretted frame <= 5
    frets, zero violations."""
    res = arrange_multi_objective(
        [_note(60, 0.0), _note(64, 0.0), _note(67, 0.0)], "guitar", solver="group_beam")
    assert res.n_violations == 0, [v["reason"] for v in res.violations]
    strings = [n["fingering"]["string_index"] for n in res.notes]
    assert len(set(strings)) == 3


# ---------------------------------------------------------------------------
# 显式保真度量 / Explicit fidelity metrics
# ---------------------------------------------------------------------------
def test_melody_fidelity_definition_out_of_range_melody_shifts():
    """越域主旋律与小提琴低音同拍: 双音物理可达性迫使旋律折叠 → melody_fidelity
    = 0; 音级内容不变 + 音区角色保持 → harmony_fidelity = 1(显式定义逐值验证)
    / Out-of-compass melody over a low bass on violin: double-stop reach forces
    the melody to fold into the bass-adjacent register → melody_fidelity = 0;
    pitch-class content invariant and register roles preserved →
    harmony_fidelity = 1 (explicit definitions, value-by-value)."""
    notes = [_note(60, 0.0, 1.0), _note(120, 0.0, 1.0)]  # 120 far above violin compass
    res = arrange_multi_objective(notes, "violin", solver="group_beam")
    m = res.metrics
    assert m["melody_fidelity"] == 0.0
    assert m["harmony_fidelity"] == 1.0
    assert m["rhythm_ratio"] == 1.0  # 节奏永不改动 / rhythm never altered
    top = max(res.notes, key=lambda n: n["midi_original"])
    assert top["octave_shift"] < 0            # 旋律被整八度下折 / melody folded down
    assert top["provenance"] == "transposed"  # 旋律移位来源 / melody-shift provenance
    # 折叠必须是整八度(120 + 12k)且落在小提琴音域内
    # / The fold must be whole-octave (120 + 12k) and land inside the compass.
    assert top["midi_arranged"] == 120 + 12 * top["octave_shift"]
    spec = get_spec("violin")
    assert spec.midi_low <= top["midi_arranged"] <= spec.midi_high
    bottom = min(res.notes, key=lambda n: n["midi_original"])
    # 低音允许为双音可达性再配八度(revoice); 音级内容必须逐音保持
    # / The bass may be revoiced by whole octaves for double-stop reach; the
    #   pitch-class content must be preserved note-for-note.
    assert sorted(n["midi_arranged"] % 12 for n in res.notes) == [0, 0]


def test_melody_fidelity_full_when_in_range():
    """域内输入: 旋律保持 1.0 / In-range input: melody fidelity 1.0."""
    res = arrange_multi_objective([_note(60, 0.0), _note(72, 0.0)], "violin",
                                  solver="group_beam")
    assert res.metrics["melody_fidelity"] == 1.0
    assert res.metrics["harmony_fidelity"] == 1.0
    assert res.metrics["pitch_ratio"] == 1.0


def test_continuity_metric_rank_matched():
    """连续性 = 相邻组同声部行 |Δmidi| 均值(构造值逐拍核对)
    / Continuity = mean rank-matched |Δmidi| across adjacent groups (hand-checked)."""
    notes = [_note(60, 0.0, 1.0), _note(67, 1.0, 1.0)]  # 单声部: |67-60| = 7
    res = arrange_multi_objective(notes, "violin", solver="group_beam")
    assert res.metrics["continuity_semitones"] == 7.0


def test_voice_crossing_counted():
    """声部交错: 原低音 40 被折到 64(+2 八度, 小提琴下界强制), 原最高音 55(G3
    空弦)保持 → 编配序颠倒, crossings 恰为 1 / Voice crossing: original bass 40
    is forced up two octaves to 64 by the violin's lower bound while the
    original top 55 (open G3) stays put → the arranged order inverts and
    crossings == 1 exactly."""
    notes = [_note(40, 0.0, 1.0), _note(55, 0.0, 1.0)]
    res = arrange_multi_objective(notes, "violin", solver="group_beam")
    arranged = {n["midi_original"]: n["midi_arranged"] for n in res.notes}
    assert arranged[40] == 64   # 40 → 最近可行八度 = +2 / nearest feasible octave
    assert arranged[55] == 55   # 域内空弦保持 / kept in range (open G)
    assert res.metrics["voice_crossings"] == 1
    assert res.metrics["melody_fidelity"] == 1.0  # 旋律(原最高音 55)保持 / melody kept


# ---------------------------------------------------------------------------
# Provenance / 可追溯性 / Traceability
# ---------------------------------------------------------------------------
def test_provenance_four_values_and_triggers():
    """provenance 四值触发: kept(域内首选)/transposed(旋律移位)/
    revoiced(非旋律移位)/reassigned(同音异弦的可演奏性重指派)
    / All four provenance values triggered: kept / transposed (melody shift) /
    revoiced (non-melody shift) / reassigned (same pitch, different string for
    playability)."""
    # kept: 孤立域内音取规范首选指法 / isolated in-range note takes the canonical pick
    solo = arrange_multi_objective([_note(72, 0.0)], "violin", solver="group_beam")
    assert solo.notes[0]["provenance"] == "kept"
    # revoiced: 非旋律低音 24 被折八度; 旋律 79(A 弦)与低音跨弦可达, 保持
    # / non-melody bass 24 folds octaves; melody 79 (A string, reachable against
    #   the folded bass on the D string) stays put
    res = arrange_multi_objective([_note(24, 0.0), _note(79, 0.0)], "violin",
                                  solver="group_beam")
    prov = {n["midi_original"]: n["provenance"] for n in res.notes}
    assert prov[79] == "kept"
    assert prov[24] == "revoiced"
    # transposed: 旋律越域被移位(见保真度测试) / melody shifted (see fidelity test)
    top = arrange_multi_objective([_note(60, 0.0), _note(120, 0.0)], "violin",
                                  solver="group_beam")
    tprov = {n["midi_original"]: n["provenance"] for n in top.notes}
    assert tprov[120] == "transposed"
    # reassigned: 同拍双音中 72 无法用规范首选(A4 弦)而改 D 弦, 音高不变
    # / in the chord context 72 cannot take its canonical A-string pick and is
    #   reassigned to the D string at the SAME pitch (playability-driven)
    chord = arrange_multi_objective([_note(24, 0.0), _note(72, 0.0)], "violin",
                                    solver="group_beam")
    cprov = {n["midi_original"]: n["provenance"] for n in chord.notes}
    assert cprov[72] == "reassigned"
    n72 = next(n for n in chord.notes if n["midi_original"] == 72)
    assert n72["octave_shift"] == 0 and n72["midi_arranged"] == 72  # 音高未变 / pitch unchanged
    # 吉他同拍双同音 → 第二个音换弦 / two guitar unisons → second note on another string
    res2 = arrange_multi_objective([_note(60, 0.0), _note(60, 0.0)], "guitar",
                                   solver="group_beam")
    prov2 = sorted(n["provenance"] for n in res2.notes)
    assert prov2 == ["kept", "reassigned"]
    strings = [n["fingering"]["string_index"] for n in res2.notes]
    assert strings[0] != strings[1]


def test_musicir_traceability_fields_and_sha():
    """MusicIR 可追溯: 原谱保留 + 编配版本 + 逐音来源 + 违规记录 + 双 SHA-256 稳定
    / MusicIR traceability: original score kept + arrangement version + per-note
    provenance + violation records + two stable SHA-256 bindings."""
    notes = _demo_violin_part()
    r1 = arrange_multi_objective(notes, "guitar", solver="group_beam")
    r2 = arrange_multi_objective(notes, "guitar", solver="group_beam")
    mir1, mir2 = to_musicir(r1), to_musicir(r2)
    assert mir1["arrangement_version"] == ARRANGEMENT_VERSION
    assert len(mir1["original_score"]) == len(notes)
    for n in mir1["notes"]:
        assert n["provenance"] in PROVENANCE_VALUES
        assert isinstance(n["violations"], list)
    assert mir1["original_score_sha256"] == mir2["original_score_sha256"]
    assert mir1["arrangement_sha256"] == mir2["arrangement_sha256"]
    assert len(mir1["original_score_sha256"]) == 64 and len(mir1["arrangement_sha256"]) == 64
    # input_index 逐音回链: original_score 与输入一一对应且音高一致
    # / Per-note back-link via input_index: original_score matches the input
    #   one-to-one with identical pitches.
    assert len(mir1["original_score"]) == len(notes)
    by_idx = {n["input_index"]: o for n, o in zip(mir1["notes"], mir1["original_score"])}
    assert len(by_idx) == len(notes)
    for i, raw in enumerate(notes):
        assert by_idx[i]["midi"] == raw["midi"]
        assert by_idx[i]["onset_beats"] == raw["onset_beats"]


# ---------------------------------------------------------------------------
# 求解器行为 / Solver behavior
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("solver", list(SOLVERS))
def test_determinism_byte_stable(solver):
    """同输入两次运行 JSON 一致(含 anneal 固定种子); solve_time_ms 是墙钟
    计量, 显式剔除后逐字段一致 / Two runs on the same input agree on every
    field (anneal included, fixed seed); solve_time_ms is wall-clock and is
    excluded explicitly, everything else compared."""
    r1 = arrange_multi_objective(_ARP, "guitar", solver=solver).to_dict()
    r2 = arrange_multi_objective(_ARP, "guitar", solver=solver).to_dict()
    r1.pop("solve_time_ms")
    r2.pop("solve_time_ms")
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)


def test_local_search_never_worse_than_its_beam_init():
    """爬山不变量: 从束解出发只接受改进 → 全目标 <= 束解全目标; 且精化后的解
    仍在组合态空间内(硬约束按构造满足, 违规数为 0)
    / Hill-climbing invariant: starting from the beam solution and only accepting
    improvements → full objective <= the beam solution's full objective; the
    refined solution stays in the composite-state space (hard constraints by
    construction → 0 violations)."""
    from engines.arrange.multi_objective import solve_group_beam, solve_local_search
    problem = _Problem(_CHORALE, "piano", ArrangeWeights())
    pick_vec, _ = solve_group_beam(problem, beam=6)
    beam_val = problem.full_objective_pickvec(pick_vec)
    ls_vec, ls_val = solve_local_search(problem, init=pick_vec)
    assert ls_val <= beam_val + 1e-9
    states = problem.states_of(ls_vec)
    assert len(states) == problem.n


def test_baseline_api_backward_compatible():
    """既有 API 不变: arrange_notes 三基线 + ArrangeResult 字段照旧
    / Existing API untouched: arrange_notes baselines + ArrangeResult fields."""
    res = arrange_notes(_demo_violin_part(), "guitar", "dp", 4)
    d = res.to_dict()
    assert d["engine"] == "engines.arrange.arranger.v1"
    assert set(d["fidelity"]) == {"pitch_ratio", "rhythm_ratio"}
    g = arrange_greedy([_note(64, 0.0)], "guitar")
    dp = arrange_dp([_note(64, 0.0)], "guitar")
    assert dp.total_cost <= g.total_cost + 1e-9  # 单声部 dp <= greedy 严格成立


def test_input_validation_errors():
    """输入校验: 空表/坏乐器名 → ValueError / Input validation: empty list and
    unknown target raise ValueError."""
    with pytest.raises(ValueError):
        arrange_multi_objective([], "violin")
    with pytest.raises(ValueError):
        arrange_multi_objective([_note(60, 0.0)], "cello")
    with pytest.raises(ValueError):
        arrange_multi_objective([_note(60, 0.0)], "violin", solver="magic")
    with pytest.raises(ValueError):
        arrange_multi_objective([_note(60, 0.0)], "violin", profile="nope")


# ---------------------------------------------------------------------------
# Pareto 契约 / Pareto contract
# ---------------------------------------------------------------------------
def test_pareto_contract_three_directions_and_distinctness():
    """Pareto 契约: 三方向候选按 DIRECTIONS 序; 指标向量齐全; 两两差异度 +
    非支配标志; 至少一对候选实质不同(不宣称单一最优)
    / Pareto contract: three direction candidates in DIRECTIONS order; complete
    metric vectors; pairwise distinctness + non-dominance flags; at least one
    pair genuinely differs."""
    pareto = arrange_pareto(_CHORALE, "piano", difficulty_level=3.0)
    d = pareto.to_dict()
    assert [c["profile"] for c in d["candidates"]] == list(DIRECTIONS)
    for c in d["candidates"]:
        for key in ("melody_fidelity", "harmony_fidelity", "pitch_ratio", "rhythm_ratio",
                    "continuity_semitones", "voice_crossings", "playability_cost",
                    "difficulty_score_heuristic"):
            assert key in c["metrics"]
        assert isinstance(c["n_violations"], int)
    assert set(d["distinctness"]) == {"melody|playability", "melody|difficulty",
                                      "playability|difficulty"}
    assert set(d["nondominated"]) == set(DIRECTIONS)
    assert all(isinstance(v, bool) for v in d["nondominated"].values())
    assert any(v > 0 for v in d["distinctness"].values())


def test_pareto_difficulty_direction_targets_requested_level():
    """难度档候选的启发式难度向用户指定等级靠拢: 相比无难度目标的旋律档,
    难度档分数距 target 更近(明确标注启发式)
    / The difficulty-direction candidate's HEURISTIC score moves TOWARD the
    requested level: strictly closer to the target than the melody-direction
    candidate (which carries no difficulty objective; explicitly heuristic)."""
    pareto = arrange_pareto(_ARP, "piano", difficulty_level=5.0)
    by = {c.profile: c for c in pareto.candidates}
    target = 5.0
    d_diff = abs(by["difficulty"].metrics["difficulty_score_heuristic"] - target)
    d_mel = abs(by["melody"].metrics["difficulty_score_heuristic"] - target)
    assert d_diff < d_mel
    assert 0.0 <= by["difficulty"].metrics["difficulty_score_heuristic"] <= 10.0


def test_difficulty_heuristic_labeled_and_bounded():
    """难度键名自带 heuristic 标签且有界 [0,10](诚实标注, 未经演奏者验证)
    / The difficulty key carries the 'heuristic' label and is bounded to [0,10]
    (honest labeling; never player-validated)."""
    res = arrange_multi_objective(_CHORALE, "piano", solver="anneal")
    assert "difficulty_score_heuristic" in res.metrics
    assert 0.0 <= res.metrics["difficulty_score_heuristic"] <= 10.0


# ---------------------------------------------------------------------------
# 指标跨验证 / Metric cross-validation
# ---------------------------------------------------------------------------
def test_metrics_core_matches_engine_metrics():
    """基准的 metrics_core(只依赖 midi 值) 与引擎 compute_metrics 数值一致
    / The benchmark's midi-only metrics_core agrees numerically with the
    engine's compute_metrics on the same solution (cross-validation)."""
    res = arrange_multi_objective(_INV, "piano", solver="anneal")
    arranged = [{"input_index": n["input_index"], "midi_arranged": n["midi_arranged"],
                 "onset_beats": n["onset_beats"], "dur_beats": n["dur_beats"]}
                for n in res.notes]
    core = metrics_core(_INV, arranged)
    for key in ("melody_fidelity", "harmony_fidelity", "pitch_ratio",
                "rhythm_ratio", "continuity_semitones"):
        assert core[key] == res.metrics[key], key
    assert core["voice_crossings"] == res.metrics["voice_crossings"]


# ---------------------------------------------------------------------------
# 导出 / Exports
# ---------------------------------------------------------------------------
def test_midi_bytes_renderable_and_independently_parsed():
    """MIDI: MThd/format0/单轨; GM 音色正确; mido 独立复读音符数与音高一致
    / MIDI: MThd header, format 0, single track; correct GM program; note
    count and pitches re-verified independently with mido."""
    res = arrange_multi_objective(_demo_violin_part(), "violin", solver="group_beam")
    data = midi_bytes(res, bpm=96.0)
    assert data[:4] == b"MThd"
    assert data[8:10] == b"\x00\x00"  # format 0
    import mido
    mid = mido.MidiFile(file=io.BytesIO(data))
    ons = [m.note for m in mid.tracks[0] if m.type == "note_on" and m.velocity > 0]
    progs = [m.program for m in mid.tracks[0] if m.type == "program_change"]
    assert progs == [40]  # GM violin / GM 小提琴
    expected = [n["midi_arranged"] for n in res.notes if not n["unplayable"]]
    # mido 复读按时间序, 引擎输出按规范序; 比较多重集合 / compare as multisets
    assert sorted(ons) == sorted(expected)
    assert len(ons) == len(expected)


def test_musicxml_roundtrip_via_partitura():
    """MusicXML: partitura 导出 → partitura.load_musicxml 独立复读, 音符数与
    音高集合一致 / MusicXML: exported via partitura and re-loaded independently;
    note count and pitch set agree."""
    res = arrange_multi_objective(_CHORALE, "piano", solver="group_beam")
    xml = musicxml_str(res, title="test")
    assert xml.lstrip().startswith("<?xml")      # 声明必须居首 / declaration first
    assert "<!-- VS-Arrange title: test" in xml  # 标题注释在文档尾部 / trailing title comment
    import partitura
    import partitura.score
    import tempfile
    import os
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "a.musicxml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(xml)
        score = partitura.load_musicxml(path)
    parts = score.parts
    assert len(parts) >= 1
    # 经 note_array_from_part 独立复读 MIDI 音高(partitura Note 对象不直接带 midi)
    # / Re-read MIDI pitches independently via note_array_from_part (partitura
    #   Note objects do not expose .midi directly).
    from partitura.utils import note_array_from_part
    na = note_array_from_part(parts[0])
    expected = [n["midi_arranged"] for n in res.notes if not n["unplayable"]]
    assert len(na) == len(expected)
    assert sorted(int(p) for p in na["pitch"]) == sorted(expected)


def test_ablation_weights_pure_function():
    """消融开关为纯函数: 置零指定项且其余权重不变 / Ablation helper is pure:
    zeroes exactly the named terms and leaves the rest untouched."""
    w = ArrangeWeights()
    w2 = w.with_ablations(("w_smooth", "w_fingering", "w_difficulty"))
    assert w2.w_smooth == 0.0 and w2.w_fingering == 0.0 and w2.w_difficulty == 0.0
    assert w2.w_melody == w.w_melody and w2.w_cross == w.w_cross
    assert w.w_smooth != 0.0  # 原对象不变 / original untouched
    with pytest.raises(ValueError):
        w.with_ablations(("w_nope",))
