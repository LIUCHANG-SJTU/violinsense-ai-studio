"""Music Academy practice-plan service (V1.0 Round 5, Agent AA).

EN: Deterministic practice-plan engine that closes the teaching loop across
    Performance Intelligence (pitch / vibrato / glide measurements), Exam
    Academy (structured ABRSM-style self-assessment) and Motion Intelligence
    (posture / bow measurements when present).

    Honesty contract (mirrors backend/app/api/maestro.py):
      - NO task, suggestion or trend point is ever fabricated. Every task
        carries ``evidence`` records that must reference a real measurement
        (measurement_id + module + metric + value + segment/timestamp); a
        rule that fires without a matching measurement raises
        ``AcademyEvidenceError`` instead of emitting an unevidenced task.
      - Thresholds are explicit module-level constants. The pitch threshold
        equals the good/developing boundary of ``engines/acoustic/feedback``
        (15 cents); rhythm/motion thresholds are declared rules-engine
        conventions, NOT engine gates.
      - ABRSM linkage is honest: plans may reference the official ABRSM
        150-point structure, but every exam-derived artifact is labeled
        "platform self-assessment / simulated" and NEVER claims to equal an
        official ABRSM examiner grade.
      - History/trend aggregates ONLY the reports actually saved through the
        API; an empty history answers ``status="no_data"`` — no synthetic
        curve.
      - Storage is in-process memory (same discipline as maestro/ensemble
        sessions): restart loses it, caps prevent abuse, nothing persists.
      - Adaptive difficulty is a deterministic documented rule (10% relative
        change between the last two history values) — no pseudo-AI.

ZH: Music Academy 练习计划服务(V1.0 Round 5, Agent AA)。把 Performance
    Intelligence(音准/揉弦/滑音实测)、Exam Academy(结构化 ABRSM 式自评)与
    Motion Intelligence(姿态/运弓实测, 若存在)闭合为统一教学循环。

    诚实契约(与 backend/app/api/maestro.py 同口径):
      - 绝不编造任务/建议/趋势点。每条任务必须携带 evidence(引用真实测量:
        measurement_id + module + metric + value + segment/timestamp); 规则
        触发却无对应测量时抛 AcademyEvidenceError, 而不是产出无证据任务。
      - 阈值为显式模块常量: 音准阈值与 engines/acoustic/feedback 的
        good/developing 分界一致(15 音分); 节奏/运弓阈值是显式声明的规则
        引擎约定, 非引擎门限。
      - ABRSM 关联如实: 计划可引用官方 150 分结构, 但所有考试衍生产物均
        标注"平台自评/模拟", 绝不宣称等同官方考官评分。
      - 历史/趋势只聚合通过 API 真实保存的报告; 空历史返回
        status="no_data", 不造曲线。
      - 存储为进程内存(与 maestro/ensemble 会话同纪律): 重启即失, 有上限,
        不落盘。
      - 自适应难度为确定性已文档化规则(最近两个历史值相对变化 10%), 无伪 AI。
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

# ---------------------------------------------------------------------------
# Thresholds / 阈值(全部显式声明, 引用即审计)
# ---------------------------------------------------------------------------
# 音准任务阈值 = engines/acoustic/feedback.py 中 good(≤15) 与 developing(>15)
# 的分界; 超过 30(needs_work) 时任务难度起步更高。
# Pitch task threshold = the good/developing band boundary in feedback.py.
PITCH_TASK_THRESHOLD_CENTS = 15.0
PITCH_SEVERE_THRESHOLD_CENTS = 30.0  # feedback.py needs_work 分界 / needs_work boundary

# 以下为规则引擎教学约定(显式声明 — 非引擎测量门限):
# Rules-engine teaching conventions (declared — NOT engine measurement gates):
RHYTHM_TASK_THRESHOLD_BEATS = 0.05   # 平均落点偏差 >0.05 拍 → 节奏任务
POSTURE_TASK_THRESHOLD_DEG = 10.0    # 姿态偏差 >10° → 姿势任务
BOW_TASK_THRESHOLD_DEG = 15.0        # 运弓角度偏差 >15° → 运弓任务

# 自适应难度规则常量(确定性): 相对变化 ≤-10% 视为改善, ≥+10% 视为退步。
# Adaptive difficulty constants (deterministic): ≤-10% relative change =
# improvement, ≥+10% = regression, else stable.
ADAPTIVE_IMPROVE_FRAC = 0.10
ADAPTIVE_REGRESS_FRAC = 0.10
DIFFICULTY_MIN = 1
DIFFICULTY_MAX = 3

# 存储上限(与 maestro 会话纪律一致 / session discipline mirrors maestro)
MAX_PLANS = 32
MAX_REPORTS = 200

Dimension = Literal["intonation", "rhythm", "posture", "bow", "exam"]


class AcademyError(KeyError):
    """Unknown plan/report id / 未知计划或报告 ID。"""


class AcademyCapacityError(RuntimeError):
    """In-memory store cap reached / 内存存储已达上限。"""


class AcademyEvidenceError(ValueError):
    """A suggestion/task lacks mandatory evidence / 缺少强制证据字段。"""


class AcademyValidationError(ValueError):
    """Malformed measurement or report payload / 测量或报告载荷非法。"""


# ---------------------------------------------------------------------------
# Evidence / 证据(每条任务与建议的唯一合法来源)
# ---------------------------------------------------------------------------
def validate_evidence(ev: dict[str, Any]) -> dict[str, Any]:
    """Validate one evidence record; raise AcademyEvidenceError if incomplete.

    Mandatory fields: module, metric, value (finite number) and at least one
    of segment_id / timestamp. This is the single gate every generated task
    and suggestion must pass — 没有测量就没有建议.

    ZH: 校验单条证据; module/metric/value(有限数值)必填, 且 segment_id 与
        timestamp 至少有其一。所有生成的任务与建议都必须通过这一道闸门。
    """
    if not isinstance(ev, dict):
        raise AcademyEvidenceError("evidence must be an object / 证据必须为对象")
    module = ev.get("module")
    metric = ev.get("metric")
    value = ev.get("value")
    if module not in ("performance", "exam", "motion"):
        raise AcademyEvidenceError(
            f"evidence.module must be performance|exam|motion, got {module!r}")
    if not isinstance(metric, str) or not metric:
        raise AcademyEvidenceError("evidence.metric must be a non-empty string")
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or value != value or value in (float("inf"), float("-inf")):
        raise AcademyEvidenceError(
            f"evidence.value must be a finite number, got {value!r}")
    if not ev.get("segment_id") and not ev.get("timestamp"):
        raise AcademyEvidenceError(
            "evidence needs segment_id or timestamp / 证据需含 segment_id 或 timestamp")
    return ev


def normalize_measurement(raw: dict[str, Any], index: int = 0) -> dict[str, Any]:
    """Normalize + validate one client-supplied measurement record.

    Returns the canonical evidence-shaped dict used by rules and stored in
    tasks; raises AcademyValidationError on malformed input (non-finite
    value, unknown module, missing metric). Segment location fields
    (segment_id / beats / measures) are optional at ingest, but a
    task-generating rule that needs a segment will only fire when present.
    A missing measurement_id gets the deterministic ``m_auto_<index>`` so
    identical input lists always normalize identically (no hidden RNG in
    task output — determinism is testable).

    ZH: 规范化并校验一条客户端测量记录, 输出证据形态的规范 dict; 非法输入
        (非有限数值/未知 module/缺 metric)抛 AcademyValidationError。分段
        定位字段可选, 但需要分段的规则仅在字段存在时触发。缺失的
        measurement_id 以确定性的 m_auto_<index> 补齐 — 同一输入列表的规范
        化结果恒等(任务输出不含隐藏随机数, 可测确定性)。
    """
    if not isinstance(raw, dict):
        raise AcademyValidationError("measurement must be an object")
    module = raw.get("module")
    if module not in ("performance", "exam", "motion"):
        raise AcademyValidationError(
            f"measurement.module must be performance|exam|motion, got {module!r}")
    metric = raw.get("metric")
    if not isinstance(metric, str) or not metric:
        raise AcademyValidationError("measurement.metric must be a non-empty string")
    value = raw.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or value != value or value in (float("inf"), float("-inf")):
        raise AcademyValidationError(
            f"measurement.value must be a finite number, got {value!r}")
    mid = raw.get("measurement_id")
    out: dict[str, Any] = {
        # 缺 ID 时用确定性补齐(见 docstring) / deterministic fallback id (see docstring)
        "measurement_id": str(mid) if mid else f"m_auto_{index:03d}",
        "module": module,
        "metric": metric,
        "value": float(value),
        "timestamp": raw.get("timestamp") or None,
    }
    # 分段定位(可选): 映射回乐谱位置(beat/小节)供错误片段定位使用。
    # Optional score-position mapping (beats / measures) for error localization.
    seg = raw.get("segment_id")
    if seg:
        out["segment_id"] = str(seg)
    for key in ("start_beat", "end_beat"):
        v = raw.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) \
                and float(v) == float(v):
            out[key] = float(v)
    for key in ("start_measure", "end_measure"):
        v = raw.get(key)
        if isinstance(v, int) and not isinstance(v, bool):
            out[key] = v
    if raw.get("label"):
        out["label"] = str(raw["label"])
    return out


# ---------------------------------------------------------------------------
# Rules: task generation (traceable, evidence-gated)
# 规则: 任务生成(可追溯, 证据闸门)
# ---------------------------------------------------------------------------
def _task_from_rule(kind: str, dim: Dimension, ms: dict[str, Any],
                    base_level: int, index: int) -> dict[str, Any]:
    """Build one task dict from the measurement that fired its rule.

    The evidence list is mandatory and cites the exact measurement id and
    value; the task id is derived from kind + position (NOT random) so the
    whole task list is a pure function of the input measurements.

    ZH: 由触发规则的那条测量构造任务; evidence 必填并引用确切测量 ID 与
        数值; task_id 由 kind + 位置派生(非随机), 整个任务列表因此是输入
        测量的纯函数。
    """
    ev = validate_evidence(dict(ms))
    reason_en = (
        f"Generated from measurement {ev['measurement_id']} "
        f"({ev['module']}/{ev['metric']} = {ev['value']:.4g}"
        + (f" at segment {ev['segment_id']}" if ev.get("segment_id") else "")
        + ")."
    )
    reason_zh = (
        f"依据测量 {ev['measurement_id']}({ev['module']}/{ev['metric']} = "
        f"{ev['value']:.4g}"
        + (f", 片段 {ev['segment_id']}" if ev.get("segment_id") else "")
        + ")生成。"
    )
    return {
        "task_id": f"t_{kind}_{index:03d}",
        "kind": kind,
        "dimension": dim,
        "difficulty_level": base_level,
        "title_en": _TASK_TITLE_EN[kind],
        "title_zh": _TASK_TITLE_ZH[kind],
        "segment_id": ev.get("segment_id"),
        "start_measure": ev.get("start_measure"),
        "end_measure": ev.get("end_measure"),
        "evidence": [ev],
        "generated_by": "rules_engine",
        "reason_en": reason_en,
        "reason_zh": reason_zh,
    }


_TASK_TITLE_EN = {
    "intonation": "Slow Intonation Lock (segment drill)",
    "rhythm": "Metronome Grid Rhythm Drill (segment drill)",
    "posture": "Posture Reset Drill (mirror check)",
    "bow": "Straight-Bow Angle Drill",
}
_TASK_TITLE_ZH = {
    "intonation": "慢速音准锁定(分段练习)",
    "rhythm": "节拍器网格节奏练习(分段练习)",
    "posture": "姿态复位练习(镜面自查)",
    "bow": "直弓角度练习",
}


def generate_tasks(measurements: list[dict[str, Any]],
                   history_by_metric: dict[str, list[float]] | None = None,
                   ) -> list[dict[str, Any]]:
    """Deterministically map measurements to practice tasks.

    Rules (all evidence-gated; a measurement outside threshold produces no
    task — silence is honest):
      - performance/mean_abs_center_cents > PITCH_TASK_THRESHOLD_CENTS
        → intonation task (severe > PITCH_SEVERE_THRESHOLD_CENTS starts at
        difficulty 3);
      - performance/mean_onset_deviation_beats > RHYTHM_TASK_THRESHOLD_BEATS
        → rhythm task;
      - motion/posture_deviation_deg > POSTURE_TASK_THRESHOLD_DEG → posture
        task; motion/bow_angle_deviation_deg > BOW_TASK_THRESHOLD_DEG → bow
        task.

    Adaptive difficulty: when ``history_by_metric`` supplies prior values for
    the rule's metric, the base level is adjusted by ``adaptive_level``.

    ZH: 确定性地把测量映射为练习任务。规则全部带证据闸门, 未超阈值的测量
        不产生任务(沉默即诚实)。自适应难度: 提供 history_by_metric 时按
        adaptive_level 调整基础难度。
    """
    hist = history_by_metric or {}
    tasks: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None]] = set()
    # 固定遍历顺序 + 确定性补齐 ID → 同输入必同输出(可测确定性)。
    # Fixed iteration order + deterministic fallback ids → identical input
    # always yields identical output (testable determinism).
    for i, ms in enumerate(measurements):
        m = normalize_measurement(ms, i)
        module, metric, value = m["module"], m["metric"], float(m["value"])
        kind: str | None = None
        dim: Dimension | None = None
        base = 2
        if module == "performance" and metric == "mean_abs_center_cents" \
                and value > PITCH_TASK_THRESHOLD_CENTS:
            kind, dim = "intonation", "intonation"
            base = 3 if value > PITCH_SEVERE_THRESHOLD_CENTS else 2
        elif module == "performance" and metric == "mean_onset_deviation_beats" \
                and value > RHYTHM_TASK_THRESHOLD_BEATS:
            kind, dim = "rhythm", "rhythm"
        elif module == "motion" and metric == "posture_deviation_deg" \
                and value > POSTURE_TASK_THRESHOLD_DEG:
            kind, dim = "posture", "posture"
        elif module == "motion" and metric == "bow_angle_deviation_deg" \
                and value > BOW_TASK_THRESHOLD_DEG:
            kind, dim = "bow", "bow"
        if kind is None or dim is None:
            continue
        # 同类任务同片段去重(保留首条, 顺序仍确定)。
        # Dedupe same kind+segment (first wins; order stays deterministic).
        key_pair = (kind, m.get("segment_id"))  # kind 此处必非 None / non-None here
        if key_pair in seen:
            continue
        seen.add(key_pair)
        level = adaptive_level(base, hist.get(metric, []))
        tasks.append(_task_from_rule(kind, dim, m, level, i))
    return tasks


def adaptive_level(base_level: int, history: list[float]) -> int:
    """Deterministic difficulty adjustment from metric history.

    Rule (documented, no pseudo-AI): with ≥2 history points in ascending
    time order, compare last vs previous — relative improvement ≥10% raises
    the level by 1 (capped at 3), relative regression ≥10% lowers it by 1
    (floored at 1), otherwise keep ``base_level``. Fewer than 2 points →
    ``base_level`` unchanged.

    ZH: 确定性难度调整。规则(已文档化, 无伪 AI): 历史值≥2 个(按时间升序)
        时, 取最后两个比较 — 相对改善 ≥10% 难度 +1(上限 3), 相对退步 ≥10%
        难度 -1(下限 1), 否则保持 base_level; 不足 2 个历史值则原样返回。
    """
    level = max(DIFFICULTY_MIN, min(DIFFICULTY_MAX, int(base_level)))
    if len(history) < 2:
        return level
    prev, last = float(history[-2]), float(history[-1])
    if prev == 0:
        return level  # prev=0 时相对比较无定义 — 保守保持 / undefined ratio: keep
    rel = (last - prev) / abs(prev)
    if rel <= -ADAPTIVE_IMPROVE_FRAC:
        level = min(DIFFICULTY_MAX, level + 1)
    elif rel >= ADAPTIVE_REGRESS_FRAC:
        level = max(DIFFICULTY_MIN, level - 1)
    return level


# ---------------------------------------------------------------------------
# Report aggregation (unified teaching report, evidence-gated)
# 报告聚合(统一练习报告, 证据闸门)
# ---------------------------------------------------------------------------
def _exam_summary(exam: dict[str, Any] | None) -> dict[str, Any] | None:
    """Summarize an Exam Academy self-assessment honestly.

    Reuses engines/accompaniment/exam_scoring.evaluate_abrsm_practice so the
    150-point domain math stays single-sourced. The output is explicitly
    labeled platform-simulated; official ABRSM grading is never claimed.

    ZH: 如实汇总 Exam Academy 自评。复用
        engines/accompaniment/exam_scoring.evaluate_abrsm_practice, 150 分
        域数学单一来源; 输出显式标注平台模拟, 绝不宣称官方考官评分。
    """
    if exam is None:
        return None
    components = exam.get("components")
    if not isinstance(components, dict):
        raise AcademyValidationError("exam.components must be an object")
    try:
        from engines.accompaniment.exam_scoring import (
            ABRSM_COMPONENT_MAX,
            evaluate_abrsm_practice,
        )
        result = evaluate_abrsm_practice(components)
    except ValueError as exc:
        raise AcademyValidationError(str(exc)) from exc
    return {
        "module": "exam",
        "components": result.components,
        "scored_points": result.scored_points,
        "possible_points": result.possible_points,
        "is_complete": result.is_complete,
        "band": result.band,
        # 诚实标签: 平台自评/模拟, 非官方 ABRSM 考官评分。
        # Honest label: platform self-assessment, NOT an official ABRSM grade.
        "label_en": (
            "Platform self-assessment using the official ABRSM 150-point "
            "structure — NOT an official ABRSM examiner grade."
        ),
        "label_zh": (
            "平台自评(采用 ABRSM 官方 150 分结构)—— 非官方 ABRSM 考官评分。"
        ),
        "component_max": dict(ABRSM_COMPONENT_MAX),
    }


def build_report(measurements: list[dict[str, Any]],
                 exam: dict[str, Any] | None = None,
                 student_id: str | None = None,
                 plan_id: str | None = None,
                 note: str | None = None) -> dict[str, Any]:
    """Aggregate the unified practice report from real measurements only.

    Modules with no supplied measurements get an explicit
    ``module_not_measured`` marker — no suggestion is invented for them.
    Every suggestion's evidence list is validated by ``validate_evidence``;
    error segments are localized back to score positions (beat / measure).

    ZH: 仅由真实测量聚合统一练习报告。无测量的模块显式标记
        module_not_measured, 不为其编造建议; 每条建议的 evidence 经
        validate_evidence 校验; 错误片段定位回乐谱位置(beat/小节)。
    """
    normalized = [normalize_measurement(m) for m in measurements]
    for m in normalized:
        validate_evidence(m)
    suggestions = []
    for t in generate_tasks(normalized):
        sev = "warning" if t["difficulty_level"] >= 3 else "info"
        suggestions.append({
            "dimension": t["dimension"],
            "severity": sev,
            "message_en": t["reason_en"].replace("Generated from", "Suggested by"),
            "message_zh": t["reason_zh"].replace("依据测量", "建议依据测量"),
            "evidence": t["evidence"],
            "source": "rules_engine",
        })
    # 错误片段定位: 按测量阈值定位并映射回乐谱位置(beat/小节)。
    # Error localization: threshold-filtered segments mapped to score positions.
    error_segments = localize_error_segments(normalized)
    modules_seen = sorted({m["module"] for m in normalized})
    module_status = {
        mod: ("measured" if mod in modules_seen else "module_not_measured")
        for mod in ("performance", "exam", "motion")
    }
    return {
        "report_id": f"r_{uuid.uuid4().hex[:8]}",
        "created_at": time.time(),
        "timestamp": time.time(),
        "student_id": student_id,
        "plan_id": plan_id,
        "note": note,
        "module_status": module_status,
        "exam": _exam_summary(exam),
        "suggestions": suggestions,
        "error_segments": error_segments,
        # 保存原始测量副本: 趋势聚合(trend_series)按报告内测量取数, 空历史
        # 如实 no_data; 不复述建议之外的新数值。
        # Keep the normalized measurements in the report: trend aggregation
        # reads them per report; empty history honestly stays no_data.
        "measurements": normalized,
        "n_measurements": len(normalized),
        "source": "rules_engine",
    }


def localize_error_segments(measurements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map threshold-failing measurements back to score positions.

    Only measurements that carry a segment (or timestamp) AND exceed their
    rule threshold are listed; each entry keeps its measurement id so the
    client can trace the exact source.

    ZH: 把超阈值的测量映射回乐谱位置。仅列出带 segment(或 timestamp)且超
        规则阈值的测量; 每条保留 measurement_id 供客户端溯源。
    """
    rules = {
        ("performance", "mean_abs_center_cents"): PITCH_TASK_THRESHOLD_CENTS,
        ("performance", "mean_onset_deviation_beats"): RHYTHM_TASK_THRESHOLD_BEATS,
        ("motion", "posture_deviation_deg"): POSTURE_TASK_THRESHOLD_DEG,
        ("motion", "bow_angle_deviation_deg"): BOW_TASK_THRESHOLD_DEG,
    }
    out: list[dict[str, Any]] = []
    for m in measurements:
        thr = rules.get((m["module"], m["metric"]))
        if thr is None or float(m["value"]) <= thr:
            continue
        out.append({
            "measurement_id": m["measurement_id"],
            "metric": m["metric"],
            "value": float(m["value"]),
            "threshold": thr,
            "segment_id": m.get("segment_id"),
            "start_beat": m.get("start_beat"),
            "end_beat": m.get("end_beat"),
            "start_measure": m.get("start_measure"),
            "end_measure": m.get("end_measure"),
            "timestamp": m.get("timestamp"),
        })
    return out


# ---------------------------------------------------------------------------
# Trend (real saved records only / 只聚合真实保存的记录)
# ---------------------------------------------------------------------------
def trend_series(reports: list[dict[str, Any]], metric: str,
                 module: str = "performance") -> dict[str, Any]:
    """Aggregate one metric's trend across actually-saved reports.

    Empty history answers ``status="no_data"`` with an empty point list —
    no synthetic curve is ever drawn.

    ZH: 聚合单个指标在已保存报告中的趋势。空历史返回 status="no_data" 且
        点列为空 — 绝不画合成曲线。
    """
    points = []
    for rep in sorted(reports, key=lambda r: r.get("timestamp", 0)):
        for ms in rep.get("measurements", []):
            if ms.get("module") == module and ms.get("metric") == metric:
                points.append({
                    "timestamp": rep.get("timestamp"),
                    "report_id": rep.get("report_id"),
                    "value": float(ms["value"]),
                })
    if not points:
        return {
            "metric": metric,
            "module": module,
            "status": "no_data",
            "message_zh": "暂无数据 — 保存真实练习报告后此处才会出现趋势。",
            "message_en": "No data yet — the trend appears only after real "
                          "practice reports are saved.",
            "points": [],
        }
    return {
        "metric": metric,
        "module": module,
        "status": "ok",
        "n_points": len(points),
        "first_value": points[0]["value"],
        "last_value": points[-1]["value"],
        "points": points,
    }


def history_by_metric(reports: list[dict[str, Any]]) -> dict[str, list[float]]:
    """Collect per-metric value histories (ascending time) for adaptation.

    ZH: 按指标收集历史值序列(时间升序), 供自适应难度使用。
    """
    out: dict[str, list[float]] = {}
    for rep in sorted(reports, key=lambda r: r.get("timestamp", 0)):
        for ms in rep.get("measurements", []):
            out.setdefault(ms["metric"], []).append(float(ms["value"]))
    return out


# ---------------------------------------------------------------------------
# Export (printable task sheet / 可打印任务单)
# ---------------------------------------------------------------------------
def export_plan_markdown(plan: dict[str, Any]) -> str:
    """Render a plan as a printable Markdown task sheet (bilingual).

    Every task line cites its evidence (measurement id + metric + value) so
    the printed sheet stays auditable.

    ZH: 把计划渲染为可打印的 Markdown 任务单(双语)。每行任务都引用其证据
        (测量 ID + 指标 + 数值), 打印后仍可审计。
    """
    lines = [
        f"# 练习计划 / Practice Plan: {plan['plan_id']}",
        "",
        f"- 目标 / Goal: {plan['goal_text']}",
        f"- 类型 / Kind: {plan['goal_kind']}"
        + (f" (ABRSM Grade {plan['grade']}, 平台自评 — 非官方评分)"
           if plan.get("grade") else ""),
        f"- 创建 / Created: {plan['created_at_iso']}",
        "",
        f"## 任务 / Tasks ({len(plan['tasks'])})",
        "",
    ]
    if not plan["tasks"]:
        lines.append("_暂无任务 — 未提供任何超阈值的真实测量, 不编造任务。_\n"
                     "_No tasks — no above-threshold real measurements were "
                     "supplied; nothing is invented._")
    for t in plan["tasks"]:
        ev = t["evidence"][0]
        seg = ev.get("segment_id") or ev.get("timestamp") or "-"
        lines.append(
            f"- **{t['title_zh']} / {t['title_en']}** "
            f"[难度 D{t['difficulty_level']}] "
            f"(片段/segment: {seg})  \n"
            f"  依据 / evidence: `{ev['measurement_id']}` "
            f"{ev['module']}/{ev['metric']} = {ev['value']:.4g}"
        )
    lines.append("")
    lines.append("> 任务由规则引擎基于真实测量生成; 无测量则无任务。")
    lines.append("> Tasks are generated by the rules engine from real "
                 "measurements only; no measurement, no task.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# In-memory store (caps; process-local, like maestro/ensemble sessions)
# 内存存储(有上限; 进程内, 与 maestro/ensemble 会话同口径)
# ---------------------------------------------------------------------------
@dataclass
class AcademyPlan:
    plan_id: str
    goal_text: str
    goal_kind: str
    grade: int | None
    created_at: float
    created_at_iso: str
    tasks: list[dict[str, Any]] = field(default_factory=list)
    measurements: list[dict[str, Any]] = field(default_factory=list)


class AcademyStore:
    """Process-local registry of plans and reports with honest caps.

    ZH: 进程内计划/报告注册表, 带如实上限; 超上限抛 AcademyCapacityError
        (端点层转 409), 不静默丢弃。
    """

    def __init__(self) -> None:
        self.plans: dict[str, AcademyPlan] = {}
        self.reports: list[dict[str, Any]] = []

    def create_plan(self, goal_text: str, goal_kind: str,
                    grade: int | None,
                    measurements: list[dict[str, Any]]) -> AcademyPlan:
        if len(self.plans) >= MAX_PLANS:
            raise AcademyCapacityError(
                f"plan cap reached ({MAX_PLANS}); close old plans first")
        now = time.time()
        plan = AcademyPlan(
            plan_id=f"p_{uuid.uuid4().hex[:8]}",
            goal_text=goal_text,
            goal_kind=goal_kind,
            grade=grade,
            created_at=now,
            created_at_iso=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        )
        self.plans[plan.plan_id] = plan
        if measurements:
            self.add_measurements(plan.plan_id, measurements)
        return plan

    def get_plan(self, plan_id: str) -> AcademyPlan:
        try:
            return self.plans[plan_id]
        except KeyError:
            raise AcademyError(plan_id) from None

    def add_measurements(self, plan_id: str,
                         measurements: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Regenerate the plan's task list from the full measurement set.

        History for adaptation comes ONLY from this plan's own accumulated
        measurements (deterministic; no cross-plan leakage).

        ZH: 以全部测量重建任务列表; 自适应历史只取本计划已累积的测量
            (确定性, 不跨计划泄漏)。
        """
        plan = self.get_plan(plan_id)
        normalized = [normalize_measurement(m) for m in measurements]
        plan.measurements = normalized
        hist: dict[str, list[float]] = {}
        for m in normalized:
            hist.setdefault(m["metric"], []).append(float(m["value"]))
        plan.tasks = generate_tasks(normalized, hist)
        return plan.tasks

    def add_report(self, report: dict[str, Any]) -> None:
        if len(self.reports) >= MAX_REPORTS:
            raise AcademyCapacityError(
                f"report cap reached ({MAX_REPORTS})")
        self.reports.append(report)

    def list_reports(self, student_id: str | None = None) -> list[dict[str, Any]]:
        if student_id is None:
            return list(self.reports)
        return [r for r in self.reports if r.get("student_id") == student_id]


MANAGER = AcademyStore()
