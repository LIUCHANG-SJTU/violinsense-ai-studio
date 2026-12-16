"""Music Academy API (V1.0 Round 5, Agent AA) — practice plans, feedback
loop, trend, teacher skeleton and printable export.

EN: Router mounted under /api/v1/academy. ALL coaching content is produced
    by backend/app/services/academy_service.py rules from REAL measurements
    supplied by the client (from Performance Intelligence / Exam Academy /
    Motion Intelligence analyses). There is no LLM and no fabricated number
    on any path here:
      POST   /plans                     create plan (+ optional measurements
                                        → task generation with traceable
                                        evidence); goal_kind abrsm_exam is
                                        explicitly labeled platform
                                        self-assessment;
      GET    /plans/{id}                plan + tasks;
      POST   /plans/{id}/measurements   regenerate tasks from a measurement
                                        bundle (evidence-gated rules);
      POST   /reports                   aggregate + save a unified practice
                                        report (performance/exam/motion);
      GET    /reports/{id}              one report;
      GET    /reports                   list history (optional student_id);
      GET    /trend                     per-metric trend; empty history
                                        honestly answers status="no_data";
      GET    /teacher/students/{sid}/reports
                                        teacher-view SKELETON — honestly
                                        labeled: the multi-teacher /
                                        multi-student permission system is
                                        NOT implemented (single-user
                                        self-hosting; no auth layer here);
      GET    /plans/{id}/export         printable export (?format=json|md).

    Storage is in-process memory (caps MAX_PLANS=32 / MAX_REPORTS=200), the
    same discipline as maestro/ensemble sessions — a restart loses data and
    the API says so; nothing is faked as persistent.

ZH: Music Academy API(V1.0 Round 5, Agent AA), 挂载于 /api/v1/academy。所有
    教学内容均由 academy_service 规则引擎基于客户端提供的真实测量(来自
    Performance Intelligence / Exam Academy / Motion Intelligence 的分析)
    产生; 任何路径都没有 LLM, 也不编造数值:
      POST   /plans                     创建计划(可附测量 → 任务生成, 依据
                                        可追溯); goal_kind=abrsm_exam 显式
                                        标注"平台自评";
      GET    /plans/{id}                计划 + 任务;
      POST   /plans/{id}/measurements   按测量束重建任务(证据闸门规则);
      POST   /reports                   聚合并保存统一练习报告
                                        (performance/exam/motion);
      GET    /reports/{id}              单条报告;
      GET    /reports                   历史列表(可选 student_id);
      GET    /trend                     指标趋势; 空历史如实返回
                                        status="no_data";
      GET    /teacher/students/{sid}/reports
                                        教师视图骨架 — 如实标注: 多教师/
                                        多学生权限体系未实现(单用户自托管,
                                        本层无鉴权);
      GET    /plans/{id}/export         可打印导出 (?format=json|md)。

    存储为进程内存(上限 MAX_PLANS=32 / MAX_REPORTS=200), 与 maestro/ensemble
    会话同纪律 — 重启即失且 API 如实说明, 不伪称持久化。
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.app.services import academy_service as svc
from backend.app.services.academy_service import (
    AcademyCapacityError,
    AcademyError,
    AcademyValidationError,
    MANAGER,
)

router = APIRouter(prefix="/academy", tags=["academy"])

# ABRSM 实用考级目前 1-8 级; 平台仅按官方结构做自评组织, 不评判等级资格。
# ABRSM practical grades are 1-8; the platform only organizes self-assessment
# around the official structure and never claims grade eligibility.
ABRSM_GRADES = (1, 2, 3, 4, 5, 6, 7, 8)
GOAL_KINDS = ("abrsm_exam", "intonation", "rhythm", "general")

TEACHER_MODE_NOTICE = {
    "notice_en": (
        "Teacher view skeleton: the multi-teacher / multi-student permission "
        "system is NOT implemented. This single-user self-hosted build simply "
        "filters saved reports by the student_id supplied by the client; "
        "there is no authentication or authorization on this endpoint."
    ),
    "notice_zh": (
        "教师视图骨架: 多教师多学生权限体系未实现。当前单用户自托管版本仅按"
        "客户端提供的 student_id 过滤已保存的报告; 本端点无任何鉴权/授权层。"
    ),
}


class SegmentIn(BaseModel):
    """Optional score-position localization / 可选乐谱位置定位。"""

    segment_id: str = Field(..., min_length=1, max_length=64)
    start_beat: Optional[float] = None
    end_beat: Optional[float] = None
    start_measure: Optional[int] = Field(default=None, ge=0)
    end_measure: Optional[int] = Field(default=None, ge=0)
    label: Optional[str] = Field(default=None, max_length=120)


class MeasurementIn(BaseModel):
    """One real measurement from a Performance/Exam/Motion analysis.

    ZH: 一条来自表现力/考试/姿态分析的真实测量记录。
    """

    measurement_id: Optional[str] = Field(default=None, max_length=64)
    module: Literal["performance", "exam", "motion"]
    metric: str = Field(..., min_length=1, max_length=64)
    value: float
    timestamp: Optional[float] = None
    segment: Optional[SegmentIn] = None

    def to_service_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "measurement_id": self.measurement_id,
            "module": self.module,
            "metric": self.metric,
            "value": self.value,
            "timestamp": self.timestamp,
        }
        if self.segment is not None:
            d["segment_id"] = self.segment.segment_id
            for k in ("start_beat", "end_beat", "start_measure", "end_measure", "label"):
                v = getattr(self.segment, k)
                if v is not None:
                    d[k] = v
        return d


class PlanCreate(BaseModel):
    """Plan creation body / 计划创建请求体。"""

    goal_text: str = Field(..., min_length=1, max_length=200,
                           description="e.g. 备考 ABRSM 5 级 / improve intonation")
    goal_kind: Literal["abrsm_exam", "intonation", "rhythm", "general"] = "general"
    grade: Optional[int] = Field(default=None, ge=1, le=8)
    measurements: list[MeasurementIn] = Field(default_factory=list)


class MeasurementBundle(BaseModel):
    """Measurement bundle for task (re)generation / 任务(重)生成测量束。"""

    measurements: list[MeasurementIn] = Field(..., min_length=1)


class ExamComponentIn(BaseModel):
    """Exam Academy self-assessment components (None = not assessed).

    ZH: Exam Academy 自评分项(None = 未评), 150 分结构与 exam_scoring 一致。
    """

    piece_a: Optional[int] = Field(default=None, ge=0, le=30)
    piece_b: Optional[int] = Field(default=None, ge=0, le=30)
    piece_c: Optional[int] = Field(default=None, ge=0, le=30)
    scales_arpeggios: Optional[int] = Field(default=None, ge=0, le=21)
    sight_reading: Optional[int] = Field(default=None, ge=0, le=21)
    aural: Optional[int] = Field(default=None, ge=0, le=18)


class ReportCreate(BaseModel):
    """Unified practice-report request / 统一练习报告请求体。"""

    plan_id: Optional[str] = None
    student_id: Optional[str] = Field(default=None, max_length=64)
    measurements: list[MeasurementIn] = Field(default_factory=list)
    exam: Optional[ExamComponentIn] = None
    note: Optional[str] = Field(default=None, max_length=300)


def _svc_error(exc: Exception, status: int) -> HTTPException:
    """Map a service exception to an honest HTTP error / 服务异常→如实 HTTP 错误。"""
    return HTTPException(status_code=status, detail=str(exc))


@router.post("/plans")
def create_plan(req: PlanCreate) -> dict[str, Any]:
    """Create a practice plan; measurements present → evidence-gated tasks.

    ZH: 创建练习计划; 附测量则经证据闸门规则生成任务(依据可追溯)。
    """
    if req.goal_kind == "abrsm_exam" and req.grade is not None \
            and req.grade not in ABRSM_GRADES:
        raise HTTPException(status_code=422, detail="grade must be 1..8")
    try:
        plan = MANAGER.create_plan(
            goal_text=req.goal_text,
            goal_kind=req.goal_kind,
            grade=req.grade,
            measurements=[m.to_service_dict() for m in req.measurements],
        )
    except svc.AcademyCapacityError as exc:
        raise _svc_error(exc, 409) from exc
    except (AcademyValidationError, svc.AcademyEvidenceError) as exc:
        raise _svc_error(exc, 422) from exc
    return plan_response(plan)


@router.get("/plans/{plan_id}")
def get_plan(plan_id: str) -> dict[str, Any]:
    """Fetch one plan with its current tasks / 取计划与当前任务。"""
    try:
        plan = MANAGER.get_plan(plan_id)
    except AcademyError:
        raise HTTPException(status_code=404, detail=f"unknown plan {plan_id}") from None
    return plan_response(plan)


@router.post("/plans/{plan_id}/measurements")
def add_measurements(plan_id: str, bundle: MeasurementBundle) -> dict[str, Any]:
    """Regenerate tasks from a measurement bundle (rules + evidence gates).

    ZH: 按测量束重建任务(规则引擎, 证据闸门); 任务生成依据引用测量 ID。
    """
    try:
        tasks = MANAGER.add_measurements(
            plan_id, [m.to_service_dict() for m in bundle.measurements])
    except AcademyError:
        raise HTTPException(status_code=404, detail=f"unknown plan {plan_id}") from None
    except (AcademyValidationError, svc.AcademyEvidenceError) as exc:
        raise _svc_error(exc, 422) from exc
    return {"plan_id": plan_id, "tasks": tasks,
            "n_measurements": len(bundle.measurements),
            "generated_by": "rules_engine"}


@router.post("/reports")
def create_report(req: ReportCreate) -> dict[str, Any]:
    """Aggregate + persist one unified practice report (in-memory store).

    ZH: 聚合并保存一条统一练习报告(进程内存储, 重启即失 — 如实告知)。
    """
    if req.plan_id:
        try:
            MANAGER.get_plan(req.plan_id)
        except AcademyError:
            raise HTTPException(
                status_code=404, detail=f"unknown plan {req.plan_id}") from None
    try:
        report = svc.build_report(
            [m.to_service_dict() for m in req.measurements],
            exam={"components": req.exam.model_dump()} if req.exam else None,
            student_id=req.student_id,
            plan_id=req.plan_id,
            note=req.note,
        )
        MANAGER.add_report(report)
    except (AcademyValidationError, svc.AcademyEvidenceError) as exc:
        raise _svc_error(exc, 422) from exc
    except AcademyCapacityError as exc:
        raise _svc_error(exc, 409) from exc
    return report


@router.get("/reports/{report_id}")
def get_report(report_id: str) -> dict[str, Any]:
    """Fetch one saved report / 取一条已保存报告。"""
    for rep in MANAGER.reports:
        if rep.get("report_id") == report_id:
            return rep
    raise HTTPException(status_code=404, detail=f"unknown report {report_id}") from None


@router.get("/reports")
def list_reports(student_id: Optional[str] = None) -> dict[str, Any]:
    """List saved practice history (optionally per student) / 历史列表。"""
    reports = MANAGER.list_reports(student_id)
    return {"n": len(reports),
            "reports": reports,
            "storage": "in_memory_process_local"}


@router.get("/trend")
def trend(metric: str = Query(..., min_length=1, max_length=64),
          module: Literal["performance", "exam", "motion"] = "performance",
          student_id: Optional[str] = None) -> dict[str, Any]:
    """Per-metric trend over REAL saved reports; empty → status="no_data".

    ZH: 单指标趋势, 只聚合真实保存的报告; 空历史如实返回 status="no_data"。
    """
    return svc.trend_series(MANAGER.list_reports(student_id), metric, module)


@router.get("/teacher/students/{student_id}/reports")
def teacher_student_reports(student_id: str) -> dict[str, Any]:
    """Teacher-view skeleton with an honest permissions disclaimer.

    ZH: 教师视图骨架, 附如实的权限声明(多教师多学生权限体系未实现)。
    """
    reports = MANAGER.list_reports(student_id)
    return {
        "student_id": student_id,
        "n_reports": len(reports),
        "reports": reports,
        **TEACHER_MODE_NOTICE,
    }


@router.get("/plans/{plan_id}/export")
def export_plan(plan_id: str,
                format: Literal["json", "md"] = "json") -> dict[str, Any] | Any:
    """Printable export (JSON or Markdown task sheet) / 可打印导出。

    Markdown content is returned as a JSON string field so the SPA can
    render/download it without a raw-text endpoint; ``format=md`` callers
    get {"format":"md","content": "<markdown>"}.
    ZH: Markdown 以 JSON 字符串字段返回, SPA 可直接渲染或下载; format=md
        时返回 {"format":"md","content": "<markdown>"}。
    """
    try:
        plan = MANAGER.get_plan(plan_id)
    except AcademyError:
        raise HTTPException(status_code=404, detail=f"unknown plan {plan_id}") from None
    body = plan_response(plan)
    if format == "md":
        return {"format": "md", "content": svc.export_plan_markdown(body)}
    return body


def plan_response(plan) -> dict[str, Any]:
    """Serialize a plan + honesty footer / 序列化计划并附如实说明。"""
    return {
        "plan_id": plan.plan_id,
        "goal_text": plan.goal_text,
        "goal_kind": plan.goal_kind,
        "grade": plan.grade,
        "created_at": plan.created_at,
        "created_at_iso": plan.created_at_iso,
        "tasks": plan.tasks,
        "measurements": plan.measurements,
        "generated_by": "rules_engine",
        "storage": "in_memory_process_local",
        # 如实边界: ABRSM 关联仅为自评组织, 非官方评分; 存储为进程内存。
        # Honest boundary: ABRSM linkage organizes self-assessment only, no
        # official scoring; storage is process-local memory.
        "disclaimer_en": (
            "Tasks are generated by a deterministic rules engine from the "
            "measurements you supplied. ABRSM-linked plans use the official "
            "150-point structure for self-assessment only — this is NOT an "
            "official ABRSM grade. Plans live in process memory and are lost "
            "on restart."
        ),
        "disclaimer_zh": (
            "任务由确定性规则引擎基于你提供的测量生成。ABRSM 关联计划仅按官方"
            "150 分结构组织自评——非官方 ABRSM 评分。计划存于进程内存, 重启即失。"
        ),
    }
