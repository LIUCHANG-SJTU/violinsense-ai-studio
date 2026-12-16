"""Arrange engine + endpoint regression (V1.0 workflow H).

锁定 / Locks down:
  - 超音域自动八度移调正确(小提琴下越界 / 钢琴上越界);
  - 吉他同音双弦选择代价差(空弦 vs 按品, 上下文敏感);
  - 钢琴单手跨度 > 14 半音且双手分配无解 → 如实标记 unplayable(不丢弃);
  - greedy vs dp 代价对比: dp <= greedy(单声部下严格成立),
    dp <= beam(beam 只探索子集);
  - 确定性: 同输入两次运行完全一致; 输入乱序 → 规范序恢复;
  - 端点契约: 独立 FastAPI app include_router(不挂载 main.py), 422 校验矩阵。

不 Mock 的部分(真实行为): 全部引擎计算与 HTTP 端点。引擎为纯函数
(无 I/O/无随机源), 测试无任何替身。
Un-mocked (real behavior): all engine computation and HTTP endpoints. The
engine is a pure function (no I/O, no RNG); the tests use no test doubles.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from fastapi.testclient import TestClient  # noqa: E402

from benchmarks.arrange_baselines import DEMO_MELODY  # noqa: E402
from engines.arrange.arranger import arrange_beam, arrange_dp, arrange_greedy  # noqa: E402
from engines.arrange.instruments import build_candidates  # noqa: E402


def _note(midi: int, onset: float, dur: float = 1.0) -> dict:
    return {"midi": midi, "onset_beats": onset, "dur_beats": dur}


# ---------------------------------------------------------------------------
# 音域裁剪 + 八度移调 / Range clipping + octave transposition
# ---------------------------------------------------------------------------
def test_violin_below_range_transposes_up_one_octave():
    """小提琴 D3(50) 越下界 → 折到 D4(62), 移位 +1, D 弦空弦
    / Violin D3(50) below G3 → folds to D4(62), shift +1, open D string."""
    res = arrange_greedy([_note(50, 0.0)], "violin")
    note = res.notes[0]
    assert note["midi_arranged"] == 62
    assert note["octave_shift"] == 1
    assert note["fingering"] == {"string_name": "D", "string_index": 1,
                                 "semitones_above_open": 0, "position": 1, "open": True}
    assert res.transposed_count == 1
    assert res.to_dict()["fidelity"] == {"pitch_ratio": 0.0, "rhythm_ratio": 1.0}
    assert note["unplayable"] is False


def test_piano_above_range_transposes_down_one_octave():
    """钢琴 C#9(116) 越上界 → 折到 G#8(104), 常用手为右手
    / Piano C#9(116) above C8 → folds to G#8(104), preferred hand = right."""
    res = arrange_greedy([_note(116, 0.0, 2.0)], "piano")
    note = res.notes[0]
    assert note["midi_arranged"] == 104
    assert note["octave_shift"] == -1
    assert note["fingering"]["hand"] == "R"
    assert res.transposed_count == 1
    assert note["onset_beats"] == 0.0 and note["dur_beats"] == 2.0  # 节奏不变 / rhythm intact


# ---------------------------------------------------------------------------
# 吉他同音双弦 / Guitar dual-string choice for the same pitch
# ---------------------------------------------------------------------------
def test_guitar_same_pitch_dual_string_cost_difference():
    """E4(64) 可在 E 弦空弦或 B 弦 5 品等处奏出 → 候选代价必然不同, 孤立音取空弦
    / E4(64) is available as open high-E or 5th fret on B etc. -> candidate costs
    differ; an isolated note takes the open string."""
    cands = build_candidates(64, "guitar")
    open_e4 = next(c for c in cands if c.string_index == 5 and c.offset == 0)
    fret5_b = next(c for c in cands if c.string_index == 4 and c.offset == 5)
    assert open_e4.unary < fret5_b.unary  # 同音双弦代价差 / dual-string cost gap
    res = arrange_greedy([_note(64, 0.0)], "guitar")
    assert res.notes[0]["fingering"] == {"string_name": "E4", "string_index": 5,
                                         "fret": 0, "finger": 0}


def test_guitar_dual_string_choice_is_context_sensitive():
    """C5(72)→E4(64): 上一音选 E4 弦 8 品后, 同一个 E4 改取 B 弦 5 品更省
    (同弦 8 品滑落代价 5.6+0.3 > 跨弦 0.8+1.05+1.25)
    / C5(72)->E4(64): after the previous note lands on high-E fret 8, the same
    E4 switches to B-string fret 5 (same-string slide 5.6+0.3 > cross-string
    0.8+1.05+1.25). 同音不同弦 = 代价敏感选择 / same pitch, context-dependent string."""
    res = arrange_greedy([_note(72, 0.0), _note(64, 1.0)], "guitar")
    assert res.notes[0]["fingering"]["string_name"] == "E4"
    assert res.notes[1]["fingering"] == {"string_name": "B3", "string_index": 4,
                                         "fret": 5, "finger": 1}


# ---------------------------------------------------------------------------
# 钢琴跨度约束拒绝 / Piano hand-span rejection
# ---------------------------------------------------------------------------
def test_piano_three_note_cluster_exceeding_both_hands_is_rejected_honestly():
    """C2/C4/C6 同拍三音簇: 任何 L/R 分配都有单手跨度 > 14 → 三音全部
    unplayable=hand_span_exceeded, 且一个都不丢
    / C2/C4/C6 simultaneous: every L/R partition leaves one hand spanning
    > 14 semitones -> all three flagged unplayable, none dropped."""
    notes = [_note(36, 0.0), _note(60, 0.0), _note(84, 0.0)]
    res = arrange_dp(notes, "piano")
    assert len(res.notes) == 3  # 不静默丢弃 / never dropped
    assert res.n_unplayable == 3
    assert all(n["unplayable"] is True and n["reason"] == "hand_span_exceeded"
               for n in res.notes)
    # 音高本身在音域内 → 不移调 / pitches are in range -> no transposition
    assert [n["midi_arranged"] for n in res.notes] == [36, 60, 84]


def test_guitar_seven_note_chord_flags_polyphony_exceeded():
    """7 同拍音 > 6 弦 → polyphony_exceeded 全组如实标记
    / 7 simultaneous notes > 6 strings -> whole group flagged polyphony_exceeded."""
    notes = [_note(m, 0.0) for m in (48, 50, 52, 53, 55, 57, 59)]
    res = arrange_dp(notes, "guitar")
    assert res.n_unplayable == 7
    assert all(n["reason"] == "polyphony_exceeded" for n in res.notes)


def test_violin_double_stop_prefers_transposition_over_unplayable():
    """G3(55)+E5(76) 同拍: 原音高作为双音不可达(唯一弦组跨中间弦) — 但八度
    自由使 E5→E4(64) 后与 G3 构成相邻 G/D 弦、框架 2 半音的可演奏双音。
    冻结权重下 W_OCTAVE=6 < W_PLAYABLE=50 → 求解器选择移调而非付不可演奏罚项,
    n_unplayable == 0 且总代价 < W_PLAYABLE。
    / G3(55)+E5(76) simultaneous: infeasible as a double stop at written pitch,
    but octave freedom turns E5->E4(64) into a playable double stop on adjacent
    G/D strings with a 2-semitone frame. Frozen weights W_OCTAVE=6 < W_PLAYABLE=50
    -> the solver transposes instead of paying the unplayability penalty:
    n_unplayable == 0 and total cost < W_PLAYABLE."""
    for solver in (arrange_greedy, arrange_dp):
        res = solver([_note(55, 0.0), _note(76, 0.0)], "violin")
        assert [n["midi_arranged"] for n in res.notes] == [55, 64]
        assert res.transposed_count == 1 and res.n_unplayable == 0
        f1, f2 = res.notes[0]["fingering"], res.notes[1]["fingering"]
        assert (f1["string_name"], f2["string_name"]) == ("G", "D")  # 相邻弦 / adjacent
        assert abs(f2["semitones_above_open"] - f1["semitones_above_open"]) <= 7
        assert res.total_cost < 50.0  # 未付不可演奏罚项 / no unplayability penalty charged


def test_violin_double_stop_unreachable_audit_path():
    """审计单元级覆盖: (55, 115) 无任何相邻弦组可行 → 双音都标记不可达
    / Unit-level audit coverage: (55, 115) has no feasible adjacent string pair
    -> both notes flagged double_stop_unreachable (honesty path exercised
    directly, independent of solver transposition freedom)."""
    from engines.arrange.instruments import Fingering, audit_group

    s_low = Fingering(octave_shift=0, midi=55, string_index=0, hand="",
                      offset=0, position=1, open=True, finger=-1, unary=0.15)
    s_high = Fingering(octave_shift=0, midi=115, string_index=3, hand="",
                       offset=39, position=6, open=False, finger=-1, unary=5.3)
    flags = audit_group("violin", [s_low, s_high], [0.0, 0.0])
    assert flags == {0: "double_stop_unreachable", 1: "double_stop_unreachable"}


# ---------------------------------------------------------------------------
# 三方法代价对比 / Cost comparison across the three baselines
# ---------------------------------------------------------------------------
def test_dp_cost_not_worse_than_greedy_and_beam():
    """20 音样例(与基准脚本同一份): dp <= greedy 且 dp <= beam; 无丢弃、无移调
    / 20-note sample (same constant as the benchmark): dp <= greedy and
    dp <= beam; nothing dropped, nothing transposed."""
    for target in ("violin", "piano", "guitar"):
        g = arrange_greedy(DEMO_MELODY, target)
        d = arrange_dp(DEMO_MELODY, target)
        b = arrange_beam(DEMO_MELODY, target, beam=4)
        assert d.total_cost <= g.total_cost + 1e-9, target
        assert d.total_cost <= b.total_cost + 1e-9, target
        for r in (g, d, b):
            assert len(r.notes) == 20
            assert r.n_unplayable == 0
            assert r.to_dict()["fidelity"] == {"pitch_ratio": 1.0, "rhythm_ratio": 1.0}


def test_fidelity_ratios_reflect_transposition():
    """72 在小提琴域内(不变), 50 越界(移到 62) → pitch_ratio = 0.5
    / 72 stays, 50 folds to 62 -> pitch_ratio = 0.5, transposed_count = 1."""
    res = arrange_greedy([_note(72, 0.0), _note(50, 0.5)], "violin")
    assert res.to_dict()["fidelity"] == {"pitch_ratio": 0.5, "rhythm_ratio": 1.0}
    assert res.transposed_count == 1


# ---------------------------------------------------------------------------
# 确定性 / Determinism
# ---------------------------------------------------------------------------
def test_determinism_same_input_bit_identical_results():
    """同输入两次运行 → 完整结果字典完全相等(含总代价浮点)
    / Same input run twice -> complete result dicts identical (incl. total cost)."""
    a = arrange_dp(DEMO_MELODY, "guitar")
    b = arrange_dp(DEMO_MELODY, "guitar")
    assert a.total_cost == b.total_cost
    assert a.to_dict() == b.to_dict()
    for solver in (arrange_greedy, arrange_beam):
        r1, r2 = solver(DEMO_MELODY, "violin"), solver(DEMO_MELODY, "violin")
        assert r1.to_dict() == r2.to_dict()


def test_input_order_canonicalization_is_stable():
    """输入乱序(严格递增 onset 的样例倒序) → 规范序恢复, 编配结果逐音一致
    / Shuffled input (reversed strictly-increasing onsets) -> canonical order
    restored; per-note arrangement identical to the ordered run."""
    ordered = arrange_dp(DEMO_MELODY, "violin")
    shuffled = arrange_dp(list(reversed(DEMO_MELODY)), "violin")

    def _key(note: dict) -> tuple:
        return (note["onset_beats"], note["midi_original"], note["midi_arranged"],
                note["unplayable"], json.dumps(note["fingering"], sort_keys=True))

    assert [_key(n) for n in ordered.notes] == [_key(n) for n in shuffled.notes]
    assert ordered.total_cost == shuffled.total_cost


# ---------------------------------------------------------------------------
# 端点契约(独立 app, 不挂载 main.py) / Endpoint contract (independent app)
# ---------------------------------------------------------------------------
@pytest.fixture()
def arrange_client():
    """独立 FastAPI app + include_router(镜像 main.py 的 API_PREFIX 挂载方式)
    / Independent FastAPI app + include_router (mirroring main.py's API_PREFIX
    mounting); main.py itself is NOT imported or touched."""
    from fastapi import FastAPI

    from backend.app.api.arrange import router

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return TestClient(app)


def test_endpoint_happy_path_and_schema(arrange_client):
    """有效请求 → 200 + 完整契约字段; POST-only 路由 GET → 405
    / Valid request -> 200 with the full contract; GET on POST-only route -> 405."""
    notes = [_note(72 + i, float(i), 1.0) for i in range(5)]
    r = arrange_client.post("/api/v1/arrange", json={
        "notes": notes, "target": "violin", "method": "dp"})
    assert r.status_code == 200
    body = r.json()
    for key in ("engine", "target", "method", "beam", "n_notes",
                "transposed_count", "n_unplayable", "total_cost",
                "avg_cost_per_note", "fidelity", "notes", "request"):
        assert key in body, key
    assert body["target"] == "violin" and body["method"] == "dp"
    assert body["n_notes"] == 5 and body["n_unplayable"] == 0
    assert body["fidelity"] == {"pitch_ratio": 1.0, "rhythm_ratio": 1.0}
    note = body["notes"][0]
    for key in ("index", "input_index", "midi_original", "midi_arranged",
                "pitch_name", "octave_shift", "onset_beats", "dur_beats",
                "unplayable", "reason", "fingering"):
        assert key in note, key
    assert note["fingering"]["string_name"] in ("G", "D", "A", "E")
    assert arrange_client.get("/api/v1/arrange").status_code == 405


def test_endpoint_beam_method_and_default_method(arrange_client):
    """method=beam 回显 beam 宽度; 缺省 method → dp
    / method=beam echoes the width; omitted method defaults to dp."""
    notes = [_note(60 + i, float(i)) for i in range(4)]
    r = arrange_client.post("/api/v1/arrange",
                            json={"notes": notes, "target": "piano",
                                  "method": "beam", "beam": 8})
    assert r.status_code == 200
    assert r.json()["method"] == "beam" and r.json()["beam"] == 8
    r2 = arrange_client.post("/api/v1/arrange",
                             json={"notes": notes, "target": "piano"})
    assert r2.status_code == 200 and r2.json()["method"] == "dp"


def test_endpoint_piano_span_rejection_survives_the_api(arrange_client):
    """跨度拒绝经 API 透传: n_unplayable=3 且 notes 长度不缩
    / Span rejection passes through the API: n_unplayable=3, notes length intact."""
    r = arrange_client.post("/api/v1/arrange", json={
        "notes": [_note(36, 0.0), _note(60, 0.0), _note(84, 0.0)],
        "target": "piano", "method": "dp"})
    assert r.status_code == 200
    body = r.json()
    assert body["n_unplayable"] == 3 and len(body["notes"]) == 3
    assert all(n["reason"] == "hand_span_exceeded" for n in body["notes"])


@pytest.mark.parametrize("payload", [
    {"notes": [], "target": "violin"},                       # 空序列 / empty
    {"notes": [_note(60, 0.0)], "target": "harp"},           # 未知乐器 / unknown target
    {"notes": [_note(60, 0.0)], "target": "violin", "method": "viterbi"},  # 未知方法
    {"notes": [_note(200, 0.0)], "target": "violin"},        # midi 越上界
    {"notes": [_note(-3, 0.0)], "target": "violin"},         # midi 越下界
    {"notes": [_note(60, 0.0)], "target": "violin", "beam": 1},   # beam 下界
    {"notes": [_note(60, 0.0)], "target": "violin", "beam": 33},  # beam 上界
    {"notes": [{"onset_beats": 0.0, "dur_beats": 1.0}], "target": "violin"},  # 缺 midi
    {"notes": [_note(60, -1.0)], "target": "violin"},        # 负 onset
    {"notes": [_note(60, 0.0, 0.0)], "target": "violin"},    # 零时长
    {"target": "violin"},                                    # 缺 notes / missing notes
])
def test_endpoint_validation_rejects_bad_input(arrange_client, payload):
    """校验矩阵: 非法输入一律 422(乐器/方法枚举、域约束、缺字段)
    / Validation matrix: all invalid inputs -> 422 (target/method enums,
    domain constraints, missing fields)."""
    r = arrange_client.post("/api/v1/arrange", json=payload)
    assert r.status_code == 422, (payload, r.status_code, r.text)
