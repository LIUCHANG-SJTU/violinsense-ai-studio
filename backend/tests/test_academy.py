"""Music Academy practice-plan service + API tests (V1.0 Round 5, Agent AA).

EN: End-to-end against the REAL app (main.py NOT modified — the academy
    router is included in the fixture, mirroring the three wiring lines the
    integrator will apply). Coverage:
      - task-generation traceability: every task cites the measurement id /
        metric / value that generated it (reason_* + evidence);
      - evidence mandatory: a rule result without a valid evidence record
        raises AcademyEvidenceError; API rejects evidence-less suggestions;
      - the four rule families (intonation / rhythm / posture / bow) fire on
        real above-threshold values and stay silent below threshold;
      - adaptive difficulty is deterministic (improving +1, regressing -1,
        stable keep, bounded 1..3, <2 points → base);
      - ABRSM 150-point domain math untouched: exam aggregation goes through
        engines/accompaniment/exam_scoring.evaluate_abrsm_practice, bounds
        enforced, and exam artifacts carry the honest
        "platform self-assessment, NOT official ABRSM" label;
      - empty history answers status="no_data" (no synthetic curve) while
        saved real reports produce a sorted series;
      - module honesty: unmeasured modules are marked module_not_measured;
      - error-segment localization maps threshold failures back to
        beat/measure positions;
      - API lifecycle: create/list/report/trend/export/teacher skeleton,
        404 unknown ids, 422 invalid payloads, 409 caps;
      - export contains task titles + evidence values (md) and round-trips
        (json).

ZH: Music Academy 练习计划服务 + API 测试(V1.0 Round 5, Agent AA)。对真实
    app 端到端(main.py 未改 — fixture 内挂载 academy 路由, 与集成者将应用
    的三行接线一致)。覆盖: 任务生成依据可追溯 / 证据强制 / 四类规则阈值
    行为 / 自适应确定性 / ABRSM 150 分域数学不破坏 / 空历史诚实
    no_data / 未测模块如实标注 / 错误片段定位回 beat/小节 / API 生命周期
    与 404/422/409 / 导出内容与回读。
"""
from __future__ import annotations

import json

import pytest

from backend.app.services import academy_service as svc
from backend.app.services.academy_service import (
    AcademyCapacityError,
    AcademyEvidenceError,
    AcademyValidationError,
    MANAGER,
    MAX_PLANS,
    adaptive_level,
    build_report,
    export_plan_markdown,
    generate_tasks,
    history_by_metric,
    localize_error_segments,
    normalize_measurement,
    trend_series,
    validate_evidence,
)

# 各规则阈值之上的"明显超阈"样本(与引擎门限间留有明显裕度, 不打擦边球)。
# Clearly-above-threshold samples (wide margins, no borderline luck).
PITCH_BAD = {"measurement_id": "mp1", "module": "performance",
             "metric": "mean_abs_center_cents", "value": 24.5,
             "segment_id": "seg_2", "start_beat": 4.0, "end_beat": 8.0,
             "start_measure": 2, "end_measure": 3}
PITCH_SEVERE = {"measurement_id": "mp2", "module": "performance",
                "metric": "mean_abs_center_cents", "value": 41.0,
                "segment_id": "seg_5", "start_measure": 5, "end_measure": 6}
PITCH_GOOD = {"measurement_id": "mp3", "module": "performance",
              "metric": "mean_abs_center_cents", "value": 6.0,
              "segment_id": "seg_1", "start_measure": 1, "end_measure": 2}
RHYTHM_BAD = {"measurement_id": "mr1", "module": "performance",
              "metric": "mean_onset_deviation_beats", "value": 0.12,
              "segment_id": "seg_3", "start_measure": 3, "end_measure": 4}
RHYTHM_OK = {"measurement_id": "mr2", "module": "performance",
             "metric": "mean_onset_deviation_beats", "value": 0.01,
             "segment_id": "seg_1", "start_measure": 1, "end_measure": 2}
POSTURE_BAD = {"measurement_id": "mo1", "module": "motion",
               "metric": "posture_deviation_deg", "value": 14.0,
               "segment_id": "seg_2", "start_measure": 2, "end_measure": 3}
BOW_BAD = {"measurement_id": "mo2", "module": "motion",
           "metric": "bow_angle_deviation_deg", "value": 22.0,
           "segment_id": "seg_4", "start_measure": 4, "end_measure": 5}
EXAM_COMPLETE = {"piece_a": 25, "piece_b": 22, "piece_c": 26,
                 "scales_arpeggios": 17, "sight_reading": 14, "aural": 12}


@pytest.fixture()
def fresh_store():
    """Isolated store so tests never read each other's state / 测试间隔离。"""
    old_plans, old_reports = MANAGER.plans, MANAGER.reports
    MANAGER.plans, MANAGER.reports = {}, []
    yield MANAGER
    MANAGER.plans, MANAGER.reports = old_plans, old_reports


@pytest.fixture()
def client(fresh_store):
    """TestClient with the academy router mounted (integrator wiring preview).

    Routes are snapshotted and restored so mounting never leaks into other
    test modules.

    ZH: 挂载 academy 路由的 TestClient(集成者接线预览); 路由快照并在结束后
        还原, 不污染其它测试模块; 内存存储按测试隔离。
    """
    from fastapi.testclient import TestClient

    from backend.app.api import academy
    from backend.app.main import app

    snapshot = list(app.router.routes)
    app.include_router(academy.router, prefix="/api/v1")
    # main.py 的 SPA catch-all(@app.get("/{full_path:path}"))在注册顺序上
    # 会遮蔽其后挂载的一切 GET 路由; 真实接线必须把 academy 路由放在
    # catch-all 之前。fixture 里做同样的重排, 保证测试与真实接线一致。
    # main.py's SPA catch-all (@app.get("/{full_path:path}")) shadows any GET
    # router mounted after it; the real wiring must register academy BEFORE
    # the catch-all. The fixture reproduces that exact ordering.
    added = list(app.router.routes[len(snapshot):])
    rest = list(app.router.routes[:len(snapshot)])
    catchall_idx = next(
        (i for i, r in enumerate(rest)
         if "full_path" in str(getattr(r, "path", ""))),
        None,
    )
    if catchall_idx is not None:
        app.router.routes = rest[:catchall_idx] + added + rest[catchall_idx:]
    try:
        yield TestClient(app)
    finally:
        app.router.routes = snapshot


# ---------------------------------------------------------------------------
# Rules: generation + traceability / 规则: 生成与可追溯
# ---------------------------------------------------------------------------
class TestTaskGeneration:
    def test_pitch_deviation_generates_traced_task(self):
        tasks = generate_tasks([PITCH_BAD])
        assert len(tasks) == 1
        t = tasks[0]
        assert t["kind"] == "intonation"
        # 生成依据必须引用测量 ID 与数值 / rationale cites id + value
        assert "mp1" in t["reason_en"] and "mp1" in t["reason_zh"]
        assert "24.5" in t["reason_en"]
        assert t["evidence"][0]["measurement_id"] == "mp1"
        assert t["evidence"][0]["value"] == 24.5
        assert t["segment_id"] == "seg_2"

    def test_severe_pitch_starts_harder(self):
        tasks = generate_tasks([PITCH_SEVERE])
        assert tasks[0]["difficulty_level"] == 3  # >30 cents = feedback.py needs_work

    def test_rhythm_and_motion_rules_fire(self):
        tasks = generate_tasks([RHYTHM_BAD, POSTURE_BAD, BOW_BAD])
        kinds = {t["kind"] for t in tasks}
        assert kinds == {"rhythm", "posture", "bow"}
        by_kind = {t["kind"]: t for t in tasks}
        assert by_kind["rhythm"]["evidence"][0]["measurement_id"] == "mr1"
        assert by_kind["bow"]["evidence"][0]["measurement_id"] == "mo2"

    def test_below_threshold_is_silent(self):
        # 未超阈值不生成任务 — 沉默即诚实 / below threshold → no task
        assert generate_tasks([PITCH_GOOD, RHYTHM_OK]) == []

    def test_deterministic_output(self):
        bundle = [PITCH_BAD, RHYTHM_BAD, PITCH_SEVERE, POSTURE_BAD]
        assert generate_tasks(bundle) == generate_tasks(bundle)

    def test_adaptive_history_adjusts_difficulty(self):
        # 历史改善(24.5→15) → 难度升 / improving history raises the level
        tasks = generate_tasks([PITCH_BAD],
                               history_by_metric={"mean_abs_center_cents": [24.5, 15.0]})
        assert tasks[0]["difficulty_level"] == 3
        # 历史退步(20→30) → 难度降 / regressing history lowers the level
        tasks = generate_tasks([PITCH_BAD],
                               history_by_metric={"mean_abs_center_cents": [20.0, 30.0]})
        assert tasks[0]["difficulty_level"] == 1

    def test_adaptive_level_bounds_and_insufficient_history(self):
        assert adaptive_level(2, []) == 2                      # <2 点 → 原值
        assert adaptive_level(2, [30.0]) == 2
        assert adaptive_level(3, [30.0, 10.0]) == 3            # 改善但已封顶
        assert adaptive_level(1, [10.0, 30.0]) == 1            # 退步但已触底
        assert adaptive_level(2, [20.0, 20.5]) == 2            # ±10% 内稳定


# ---------------------------------------------------------------------------
# Evidence discipline / 证据纪律
# ---------------------------------------------------------------------------
class TestEvidenceDiscipline:
    def test_validate_evidence_rejects_missing_fields(self):
        base = {"module": "performance", "metric": "mean_abs_center_cents",
                "value": 20.0, "segment_id": "seg_1"}
        assert validate_evidence(dict(base)) == base
        for mutate in (
            lambda e: e.pop("module"),
            lambda e: e.pop("metric"),
            lambda e: e.pop("value"),
            lambda e: e.pop("segment_id"),          # 无 segment 也无 timestamp
            lambda e: e.__setitem__("value", float("nan")),
            lambda e: e.__setitem__("value", "24.5"),
            lambda e: e.__setitem__("module", "vibro"),
        ):
            e = dict(base)
            mutate(e)
            with pytest.raises(AcademyEvidenceError):
                validate_evidence(e)

    def test_timestamp_alone_satisfies_localization(self):
        ev = {"module": "motion", "metric": "posture_deviation_deg",
              "value": 12.0, "timestamp": 1730000000.0}
        assert validate_evidence(ev) == ev

    def test_generated_tasks_always_carry_valid_evidence(self):
        for ms in (PITCH_BAD, RHYTHM_BAD, POSTURE_BAD, BOW_BAD, PITCH_SEVERE):
            for t in generate_tasks([ms]):
                validate_evidence(t["evidence"][0])

    def test_task_without_evidence_raises(self):
        # 规则产物被篡改删除证据 → 校验闸门拦截 / tampered evidence → gate
        t = generate_tasks([PITCH_BAD])[0]
        t["evidence"] = []
        with pytest.raises(AcademyEvidenceError):
            validate_evidence(t["evidence"][0] if t["evidence"] else {})

    def test_normalize_rejects_malformed_measurements(self):
        for bad in (
            {"module": "esp", "metric": "x", "value": 1.0},
            {"module": "performance", "metric": "", "value": 1.0},
            {"module": "performance", "metric": "m", "value": float("inf")},
            {"module": "performance", "metric": "m", "value": None},
            "not-a-dict",
        ):
            with pytest.raises(AcademyValidationError):
                normalize_measurement(bad)

    def test_normalize_fills_deterministic_ids(self):
        a = normalize_measurement({"module": "performance", "metric": "m",
                                   "value": 1.0})
        b = normalize_measurement({"module": "performance", "metric": "m",
                                   "value": 1.0})
        assert a["measurement_id"] == b["measurement_id"] == "m_auto_000"


# ---------------------------------------------------------------------------
# ABRSM domain math / ABRSM 总分域数学
# ---------------------------------------------------------------------------
class TestAbrsmDomainMath:
    def test_exam_summary_uses_engine_scoring(self):
        rep = build_report([], exam={"components": EXAM_COMPLETE})
        ex = rep["exam"]
        # 总分 = 各分项之和(30+30+30+21+21+18 结构) / total = exact sum
        assert ex["scored_points"] == sum(EXAM_COMPLETE.values()) == 116
        assert ex["possible_points"] == 150
        assert ex["is_complete"] is True

    def test_exam_bounds_enforced(self):
        bad = dict(EXAM_COMPLETE, piece_a=31)
        with pytest.raises(AcademyValidationError):
            build_report([], exam={"components": bad})

    def test_exam_partial_never_fakes_total(self):
        rep = build_report([], exam={"components": {"piece_a": 25}})
        ex = rep["exam"]
        assert ex["scored_points"] == 25
        assert ex["possible_points"] == 30   # 只按已评项计可能分
        assert ex["is_complete"] is False

    def test_exam_artifacts_carry_honest_platform_label(self):
        rep = build_report([], exam={"components": EXAM_COMPLETE})
        assert "NOT an official ABRSM" in rep["exam"]["label_en"]
        assert "非官方" in rep["exam"]["label_zh"]


# ---------------------------------------------------------------------------
# Report aggregation + honesty / 报告聚合与诚实边界
# ---------------------------------------------------------------------------
class TestReportAggregation:
    def test_suggestions_carry_evidence(self):
        rep = build_report([PITCH_BAD, POSTURE_BAD])
        dims = {s["dimension"] for s in rep["suggestions"]}
        assert dims == {"intonation", "posture"}
        for s in rep["suggestions"]:
            validate_evidence(s["evidence"][0])
            assert s["source"] == "rules_engine"

    def test_no_measurements_no_suggestions(self):
        rep = build_report([])
        assert rep["suggestions"] == []
        assert rep["error_segments"] == []
        assert rep["module_status"] == {
            "performance": "module_not_measured",
            "exam": "module_not_measured",
            "motion": "module_not_measured",
        }

    def test_unmeasured_modules_are_labeled(self):
        rep = build_report([PITCH_BAD])
        assert rep["module_status"]["performance"] == "measured"
        assert rep["module_status"]["motion"] == "module_not_measured"

    def test_error_segment_localization_maps_score_position(self):
        loc = localize_error_segments([PITCH_BAD, PITCH_GOOD, RHYTHM_BAD])
        assert len(loc) == 2
        pitch_loc = next(l for l in loc if l["measurement_id"] == "mp1")
        assert pitch_loc["start_measure"] == 2 and pitch_loc["end_measure"] == 3
        assert pitch_loc["start_beat"] == 4.0
        assert pitch_loc["threshold"] == svc.PITCH_TASK_THRESHOLD_CENTS
        assert all(l["measurement_id"] != "mp3" for l in loc)  # 合格段不入选


# ---------------------------------------------------------------------------
# Trend honesty / 趋势诚实
# ---------------------------------------------------------------------------
class TestTrend:
    def test_empty_history_answers_no_data(self):
        tr = trend_series([], "mean_abs_center_cents")
        assert tr["status"] == "no_data" and tr["points"] == []
        assert "暂无数据" in tr["message_zh"]

    def test_real_reports_produce_sorted_series(self):
        r1 = build_report([dict(PITCH_BAD, value=30.0)])
        r2 = build_report([dict(PITCH_BAD, value=20.0)])
        r2["timestamp"] = r1["timestamp"] + 10
        tr = trend_series([r2, r1], "mean_abs_center_cents")
        assert tr["status"] == "ok" and tr["n_points"] == 2
        assert [p["value"] for p in tr["points"]] == [30.0, 20.0]  # 时间升序
        assert tr["first_value"] == 30.0 and tr["last_value"] == 20.0

    def test_history_by_metric_groups_for_adaptation(self):
        r1 = build_report([dict(PITCH_BAD, value=30.0)])
        r2 = build_report([dict(PITCH_BAD, value=20.0)])
        h = history_by_metric([r1, r2])
        assert h["mean_abs_center_cents"] == [30.0, 20.0]


# ---------------------------------------------------------------------------
# API lifecycle / API 生命周期
# ---------------------------------------------------------------------------
def api_shape(ms: dict) -> dict:
    """Convert a flat service-level sample to the API's MeasurementIn shape.

    The API model nests localization under ``segment`` (flat keys would be
    dropped as unknown fields, which would then honestly fail the
    evidence-location gate — we test the intended shape, not the accident).

    ZH: 把扁平的服务层样本转成 API 的 MeasurementIn 形态(定位字段嵌套在
        segment 下; 扁平键会被忽略, 进而被证据定位闸门如实拒绝 — 测试的是
        预期形态而非巧合)。
    """
    body: dict = {"measurement_id": ms.get("measurement_id"),
                  "module": ms["module"], "metric": ms["metric"],
                  "value": ms["value"], "timestamp": ms.get("timestamp")}
    seg = {k: ms[k] for k in ("segment_id", "start_beat", "end_beat",
                              "start_measure", "end_measure", "label")
           if k in ms and ms[k] is not None}
    if seg:
        body["segment"] = seg
    return body


class TestApi:
    def test_plan_create_and_get(self, client):
        r = client.post("/api/v1/academy/plans", json={
            "goal_text": "备考 ABRSM 5 级", "goal_kind": "abrsm_exam",
            "grade": 5,
            "measurements": [
                {"module": "performance", "metric": "mean_abs_center_cents",
                 "value": 24.5, "segment": {"segment_id": "seg_2",
                                            "start_measure": 2, "end_measure": 3}},
            ]})
        assert r.status_code == 200
        body = r.json()
        assert body["tasks"] and body["tasks"][0]["kind"] == "intonation"
        assert "NOT an official ABRSM" in body["disclaimer_en"]
        pid = body["plan_id"]
        got = client.get(f"/api/v1/academy/plans/{pid}")
        assert got.status_code == 200
        assert got.json()["goal_text"] == "备考 ABRSM 5 级"

    def test_plan_without_measurements_has_no_tasks(self, client):
        r = client.post("/api/v1/academy/plans", json={
            "goal_text": "改善音准", "goal_kind": "intonation"})
        assert r.status_code == 200
        assert r.json()["tasks"] == []  # 无测量不造任务 / no measurement, no task

    def test_measurements_endpoint_regenerates_tasks(self, client):
        pid = client.post("/api/v1/academy/plans", json={
            "goal_text": "节奏专项"}).json()["plan_id"]
        r = client.post(f"/api/v1/academy/plans/{pid}/measurements", json={
            "measurements": [
                {"measurement_id": "mr9", "module": "performance",
                 "metric": "mean_onset_deviation_beats", "value": 0.2,
                 "segment": {"segment_id": "seg_7", "start_measure": 7}},
            ]})
        assert r.status_code == 200
        tasks = r.json()["tasks"]
        assert tasks[0]["kind"] == "rhythm"
        assert "mr9" in tasks[0]["reason_zh"]

    def test_unknown_plan_404(self, client):
        assert client.get("/api/v1/academy/plans/p_nope").status_code == 404
        assert client.post("/api/v1/academy/plans/p_nope/measurements",
                           json={"measurements": [
                               {"module": "performance", "metric": "m",
                                "value": 1.0}]}).status_code == 404

    def test_invalid_payloads_422(self, client):
        # 空 goal / 非法 grade / 非有限数值 / 空 measurement 束
        assert client.post("/api/v1/academy/plans",
                           json={"goal_text": ""}).status_code == 422
        assert client.post("/api/v1/academy/plans", json={
            "goal_text": "x", "goal_kind": "abrsm_exam",
            "grade": 9}).status_code == 422
        # 注: 非有限数值在 HTTP 层不可 JSON 编码(测试客户端 allow_nan=False),
        # 有限性闸门已在服务层单测覆盖; 这里测 API 层的 metric 非法。
        # Note: non-finite floats can't be JSON-encoded at the HTTP layer
        # (allow_nan=False); the finiteness gate is covered by the service
        # unit test — here we exercise an invalid metric at the API layer.
        assert client.post("/api/v1/academy/plans", json={
            "goal_text": "x", "measurements": [
                {"module": "performance", "metric": "",
                 "value": 1.0}]}).status_code in (400, 422)
        pid = client.post("/api/v1/academy/plans",
                          json={"goal_text": "x"}).json()["plan_id"]
        assert client.post(f"/api/v1/academy/plans/{pid}/measurements",
                           json={"measurements": []}).status_code == 422
        assert client.post(f"/api/v1/academy/plans/{pid}/measurements",
                           json={"measurements": [
                               {"module": "performance", "metric": "m",
                                "value": 1.0}]}).status_code == 200

    def test_report_lifecycle_and_trend(self, client):
        rep = client.post("/api/v1/academy/reports", json={
            "student_id": "stu_a",
            "measurements": [
                {"measurement_id": "mt1", "module": "performance",
                 "metric": "mean_abs_center_cents", "value": 28.0,
                 "segment": {"segment_id": "seg_1", "start_measure": 1}}],
            "exam": EXAM_COMPLETE,
        })
        assert rep.status_code == 200
        body = rep.json()
        rid = body["report_id"]
        # 报告里: 建议、考试汇总、未测模块、错误定位都在
        assert body["suggestions"][0]["dimension"] == "intonation"
        assert body["exam"]["scored_points"] == 116
        assert body["module_status"]["motion"] == "module_not_measured"
        assert body["error_segments"][0]["start_measure"] == 1
        got = client.get(f"/api/v1/academy/reports/{rid}")
        assert got.status_code == 200
        tr = client.get(
            "/api/v1/academy/trend",
            params={"metric": "mean_abs_center_cents", "student_id": "stu_a"},
        ).json()
        assert tr["status"] == "ok" and tr["points"][0]["value"] == 28.0
        # 其它学生为空历史 → 如实 no_data / other student → honest no_data
        tr2 = client.get(
            "/api/v1/academy/trend",
            params={"metric": "mean_abs_center_cents", "student_id": "stu_b"},
        ).json()
        assert tr2["status"] == "no_data"

    def test_report_requires_evidence_shaped_measurements(self, client):
        # metric 非法(空串) → API 层 422 / invalid metric → API-layer 422
        # (非有限数值的闸门在服务层单测覆盖 / finiteness gate covered in
        # TestEvidenceDiscipline via normalize_measurement)
        r = client.post("/api/v1/academy/reports", json={
            "measurements": [{"module": "performance", "metric": "",
                              "value": 1.0}]})
        assert r.status_code in (400, 422)

    def test_report_rejects_unlocatable_measurement(self, client):
        # 无 segment 且无 timestamp 的测量 → 证据定位闸门拒绝(422):
        # 没有测量就没有建议 — 反馈必须可定位到乐谱或时间。
        # A measurement with neither segment nor timestamp is rejected by the
        # evidence-location gate (422): no measurement, no suggestion —
        # feedback must be localizable to the score or a time.
        r = client.post("/api/v1/academy/reports", json={
            "measurements": [{"module": "performance",
                              "metric": "mean_abs_center_cents",
                              "value": 24.5}]})
        assert r.status_code == 422
        assert "segment_id or timestamp" in r.json()["detail"]

    def test_report_unknown_plan_404(self, client):
        r = client.post("/api/v1/academy/reports",
                        json={"plan_id": "p_missing"})
        assert r.status_code == 404

    def test_teacher_skeleton_honest_notice(self, client):
        client.post("/api/v1/academy/reports", json={
            "student_id": "stu_a",
            "measurements": [{"module": "performance",
                              "metric": "mean_abs_center_cents", "value": 24.5,
                              "segment": {"segment_id": "seg_1",
                                          "start_measure": 1}}]})
        r = client.get("/api/v1/academy/teacher/students/stu_a/reports")
        assert r.status_code == 200
        body = r.json()
        assert body["n_reports"] == 1
        assert "未实现" in body["notice_zh"] and "NOT implemented" in body["notice_en"]

    def test_export_markdown_contains_tasks_and_evidence(self, client):
        pid = client.post("/api/v1/academy/plans", json={
            "goal_text": "备考 ABRSM 5 级",
            "measurements": [api_shape(PITCH_BAD)]}).json()["plan_id"]
        r = client.get(f"/api/v1/academy/plans/{pid}/export",
                       params={"format": "md"})
        assert r.status_code == 200
        md = r.json()["content"]
        assert "练习计划 / Practice Plan" in md
        assert "慢速音准锁定" in md and "mp1" in md and "24.5" in md
        assert "非官方" in md or "规则引擎" in md

    def test_export_json_roundtrip(self, client):
        pid = client.post("/api/v1/academy/plans", json={
            "goal_text": "x",
            "measurements": [api_shape(PITCH_BAD)]}).json()["plan_id"]
        body = client.get(f"/api/v1/academy/plans/{pid}/export").json()
        # JSON 导出可完整回读 / JSON export round-trips
        reparsed = json.loads(json.dumps(body))
        assert reparsed["tasks"][0]["evidence"][0]["measurement_id"] == "mp1"

    def test_empty_plan_export_states_honest_empty(self, client):
        pid = client.post("/api/v1/academy/plans",
                          json={"goal_text": "x"}).json()["plan_id"]
        md = client.get(f"/api/v1/academy/plans/{pid}/export",
                        params={"format": "md"}).json()["content"]
        assert "不编造任务" in md or "nothing is invented" in md

    def test_plan_cap_409(self, client, fresh_store):
        for i in range(MAX_PLANS):
            assert client.post("/api/v1/academy/plans", json={
                "goal_text": f"g{i}"}).status_code == 200
        r = client.post("/api/v1/academy/plans", json={"goal_text": "over"})
        assert r.status_code == 409
        with pytest.raises(AcademyCapacityError):
            MANAGER.create_plan("over", "general", None, [])


# ---------------------------------------------------------------------------
# Storage honesty / 存储诚实
# ---------------------------------------------------------------------------
class TestStorage:
    def test_store_is_process_local_and_capped(self, fresh_store):
        plan = MANAGER.create_plan("goal", "general", None, [PITCH_BAD])
        assert plan.tasks[0]["kind"] == "intonation"
        assert MANAGER.list_reports() == []
        assert len(MANAGER.plans) == 1

    def test_new_store_report_roundtrip(self):
        # 构造全新 store(不经 fixture 重绑) — 回归: reports 容器必须是 list,
        # 保存后可按 student_id 读回(曾经 {} 初始化只在真实服务路径上爆 500,
        # fixture 重绑把它遮住了 — 本测试直接覆盖构造路径)。
        # A brand-new store (no fixture rebinding) — regression: the reports
        # container must be a list and read back by student_id (a `{}` init
        # once blew up as 500 only on the real server path; the fixture hid
        # it — this test covers the constructor directly).
        s = svc.AcademyStore()
        rep = build_report([PITCH_BAD], student_id="s1")
        s.add_report(rep)
        assert isinstance(s.reports, list)
        assert s.list_reports("s1")[0]["report_id"] == rep["report_id"]
        assert s.list_reports("other") == []
