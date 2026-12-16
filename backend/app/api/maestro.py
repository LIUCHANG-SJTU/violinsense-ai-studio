"""AI Maestro teaching-agent API (V1.0 workflow L).

EN: Deterministic tool-orchestrated teaching feedback. The endpoint NEVER
    invents numbers: every metric quoted in feedback/plan comes from a real
    engine measurement returned by the whitelisted tools, and every threshold
    cited is a constant that lives in engine code (int bands from
    engines/acoustic/feedback.py, vibrato/glide gates from
    engines/expression/pitch_center.py) or a rules-engine convention declared
    below. No LLM output is produced here — `source` is always "rules_engine"
    on this path; the Qwen GPU mode is reserved at POST /maestro/chat and
    answers 409 with a fallback hint until the GPU worker is online.

    Endpoints (all under /api/v1/maestro, mounted in main.py — file untouched):
      POST   /session              create an in-memory teaching session
                                   (capped like the ensemble session manager);
      DELETE /session/{sid}        close a session;
      POST   /feedback             tool orchestration: whitelisted calls to the
                                   REAL endpoint functions
                                   (expression/analyze, arrange) + validated
                                   ingestion of an audiotools analyze result →
                                   structured evidence → deterministic
                                   rules-based teaching feedback + practice
                                   plan → {evidence, feedback, plan, source};
                                   legacy chat contract (question + evidence →
                                   ModelGateway deterministic coach) is
                                   preserved for the existing Maestro page;
      POST   /chat                 reserved Qwen2.5-Omni entry; 409 + rules-
                                   engine fallback hint while GPU unavailable.

    Honest limits (not hidden):
      - audiotools/analyze consumes an uploaded FILE, so it cannot be re-run
        from a JSON payload; the tool "acoustics_ingest" therefore VALIDATES
        and ingests a client-supplied audiotools analyze result verbatim
        (scalars only, arrays dropped) instead of recomputing it;
      - in-memory sessions only (like ensemble): process restart loses them,
        caps prevent abuse; nothing is persisted to disk/DB.

ZH: AI Maestro 教学智能体 API(V1.0 工作流 L)。确定性工具编排: 白名单内调用
    真实端点函数(expression/analyze 揉弦与音准、arrange 编配建议)并对客户端
    已取得的 audiotools analyze 结果做校验与提取, 产出结构化证据, 再由规则
    引擎生成确定性教学反馈与练习计划。反馈/计划中引用的每个数值都来自真实
    引擎测量, 每个阈值都是引擎代码中的常量(音准分级来自
    engines/acoustic/feedback.py, 揉弦/滑音门限来自
    engines/expression/pitch_center.py)或下方显式声明的规则引擎约定 — 绝不
    编造数值。本路径 source 恒为 "rules_engine"; Qwen GPU 模式在
    POST /maestro/chat 预留, GPU worker 上线前一律 409 并附规则式降级提示。

    诚实边界(明示非隐藏):
      - audiotools/analyze 输入是上传文件, 无法由 JSON 直接重算, 因此
        "acoustics_ingest" 工具只做"校验 + 原样提取标量"(丢弃数组), 不伪称
        重算;
      - 会话与 ensemble 同口径: 纯内存, 进程重启即失, 有上限, 不落盘不入库。
"""
from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

# 真实端点函数(白名单编排的调用目标 — 与 HTTP 路由同一条代码路径)
# Real endpoint functions (orchestration targets — the same code path as HTTP).
from .arrange import ArrangeNoteIn, ArrangeRequest, MAX_NOTES as ARRANGE_MAX_NOTES
from .arrange import arrange as arrange_endpoint
from .expression import (
    MAX_SERIES_LEN as EXPRESSION_MAX_SERIES_LEN,
    ExpressionAnalyzeRequest,
    analyze_expression as expression_analyze_endpoint,
)
from engines.acoustic.feedback import _band as intonation_band  # noqa: PLC2701
from engines.expression.pitch_center import (
    GLIDE_MIN_NET_CENTS,
    VIBRATO_MIN_EXTENT_CENTS,
    VIBRATO_MIN_STEADY_FRAMES,
    VIBRATO_MIN_STEADY_SEC,
    VIBRATO_RATE_MAX_HZ,
    VIBRATO_RATE_MIN_HZ,
)
from model_gateway.gateway import get_model_gateway

router = APIRouter(prefix="/maestro", tags=["maestro"])

# ---------------------------------------------------------------------------
# Caps (session discipline mirrors services/ensemble_session.py)
# 上限(会话纪律与 ensemble 会话管理器同口径)
# ---------------------------------------------------------------------------
MAX_SESSIONS = 32
MAX_TURNS_PER_SESSION = 50
MAX_PITCH_SERIES = 64          # 一次反馈最多分析 64 个音符 / notes per feedback
MAX_SCORE_NOTES = ARRANGE_MAX_NOTES  # 与 arrange 端点上限一致(500)

# ---------------------------------------------------------------------------
# Tool whitelist — anything outside this set is rejected with 422.
# 工具白名单 — 白名单之外的任何工具名一律 422 拒绝。
# ---------------------------------------------------------------------------
ALLOWED_TOOLS = frozenset({"expression_analyze", "arrange", "acoustics_ingest"})
TOOL_ORDER = ("expression_analyze", "arrange", "acoustics_ingest")  # 固定执行顺序

# 规则引擎教学约定(显式声明 — 非引擎测量门限, 仅用于文案分支)
# Rules-engine teaching conventions (declared, NOT engine measurement gates).
SNR_HINT_LOW_DB = 20.0            # 低于 20dB 建议改善录音环境 / recording-env hint
RHYTHM_GRID_STEP_BEATS = 0.25     # 十六分音符网格 / sixteenth-note grid
RHYTHM_GRID_TOL_BEATS = 0.01      # 网格对齐容差(拍) / grid snap tolerance (beats)
PLAN_MINUTES_DEFAULT = 5          # 单项计划默认时长(分钟) / default drill minutes
DRILL_BPM_DRONE = 60              # 与 ModelGateway 既有处方一致 / matches gateway drills
DRILL_BPM_SCALE = 64
DRILL_BPM_VIBRATO = 72

# audiotools analyze 结果中认可提取的标量字段(数组一律不回显)
# Recognized scalar fields of an audiotools analyze result (arrays never echoed).
_ACOUSTICS_SCALARS = (
    "duration_sec",
    "rms",
    "peak",
    "noise_floor_rms",
    "snr_ratio",
    "snr_db",
    "zero_crossing_rate",
    "spectral_centroid_hz",
)
_ACOUSTICS_TUNING_KEYS = ("ref_hz", "estimated_f0_hz", "deviation_cents", "method")
_ACOUSTICS_DECAY_KEYS = ("tau_sec", "envelope_db_per_sec")


# ---------------------------------------------------------------------------
# Session management (in-memory, capped; mirrors ensemble_session pattern)
# 会话管理(纯内存, 有上限; 参照 ensemble_session 模式)
# ---------------------------------------------------------------------------
@dataclass
class MaestroSession:
    """One teaching session: id + bounded feedback-turn history.

    ZH: 一个教学会话: id + 有界的反馈轮次历史(只存轮次摘要, 不存原始数据)。
    """

    session_id: str
    created_at: float
    label: str
    turns: list[dict[str, Any]] = field(default_factory=list)


class MaestroSessionError(KeyError):
    """Raised when a session id is unknown (mapped to HTTP 404).

    ZH: 会话 id 不存在时抛出(端点层映射为 404)。
    """


class MaestroSessionManager:
    """进程内教学会话注册表(创建/记录轮次/关闭, 上限与 ensemble 对齐)。"""

    _sessions: dict[str, MaestroSession]   # 仅类型声明, 实例在 __init__ 各自持有

    def __init__(self) -> None:
        self._sessions = {}

    def create(self, label: str = "") -> str:
        if len(self._sessions) >= MAX_SESSIONS:
            raise RuntimeError(f"会话数超上限 {MAX_SESSIONS}")
        sid = uuid.uuid4().hex[:12]
        self._sessions[sid] = MaestroSession(
            session_id=sid, created_at=time.time(), label=label)
        return sid

    def get(self, sid: str) -> MaestroSession:
        sess = self._sessions.get(sid)
        if sess is None:
            raise MaestroSessionError(sid)
        return sess

    def record_turn(self, sid: str, turn: dict[str, Any]) -> int:
        """Append a bounded turn summary; over the cap → RuntimeError (409).

        ZH: 追加一轮反馈摘要; 超上限抛 RuntimeError(端点层映射为 409)。
        """
        sess = self.get(sid)
        if len(sess.turns) >= MAX_TURNS_PER_SESSION:
            raise RuntimeError(f"会话轮次数超上限 {MAX_TURNS_PER_SESSION}")
        sess.turns.append(turn)
        return len(sess.turns)

    def close(self, sid: str) -> None:
        self.get(sid)
        self._sessions.pop(sid, None)

    def close_all(self) -> None:
        for sid in list(self._sessions):
            self._sessions.pop(sid, None)


MANAGER = MaestroSessionManager()


# ---------------------------------------------------------------------------
# Request models
# 请求模型
# ---------------------------------------------------------------------------
class NoteSeries(BaseModel):
    """One note's frame-level pitch series (expression/analyze input shape).

    ZH: 单音帧级 F0 序列(即 expression/analyze 的输入形态); 结构校验由
        pydantic 承担, 语义校验(有限性/递增性)由引擎承担并按音符记录。
    """

    note_id: str | None = Field(default=None, max_length=120)
    ref_hz: float = Field(default=261.63, gt=0.0, le=20000.0)
    f0_hz: list[float] = Field(min_length=2, max_length=EXPRESSION_MAX_SERIES_LEN)
    times: list[float] = Field(min_length=2, max_length=EXPRESSION_MAX_SERIES_LEN)


class ScoreNoteIn(BaseModel):
    """One MusicIR-style note for the arrange tool (minimal event subset).

    ZH: 编配工具的 MusicIR 风格单音符(最小事件子集), 上限与 arrange 一致。
    """

    midi: int = Field(ge=0, le=127)
    onset_beats: float = Field(ge=0.0, le=1e6)
    dur_beats: float = Field(gt=0.0, le=1e6)


class PracticeData(BaseModel):
    """Measured practice inputs. At least one source must be non-empty.

    ZH: 实测练习数据(音高序列 / 乐谱音符 / audiotools 声学结果); 至少一项
        非空, 否则反馈层会如实返回"无可测量证据"。tools 显式选择白名单子集,
        缺省 auto = 数据齐备的工具全部执行。
    """

    pitch_series: list[NoteSeries] = Field(
        default_factory=list, max_length=MAX_PITCH_SERIES)
    score_notes: list[ScoreNoteIn] = Field(
        default_factory=list, max_length=MAX_SCORE_NOTES)
    acoustics: dict[str, Any] | None = None
    tools: list[str] | None = Field(default=None, max_length=len(ALLOWED_TOOLS) + 8)


class MaestroFeedbackRequest(BaseModel):
    """Unified feedback request.

    EN: Two modes discriminated at request time:
        - practice_data present → deterministic tool orchestration
          (source="rules_engine", new Maestro Studio contract);
        - otherwise question present → legacy ModelGateway deterministic
          evidence coach (exact contract the existing Maestro chat page uses;
          kept so that page keeps working untouched).
    ZH: 请求内判别两种模式: 带 practice_data 走确定性工具编排(新 Maestro
        Studio 契约, source="rules_engine"); 只带 question 走既有
        ModelGateway 确定性证据教练(现有 Maestro 对话页契约, 保持不变)。
    """

    # --- legacy coach fields(既有对话页契约, 保留不变) ---
    question: str | None = Field(default=None, min_length=1, max_length=2000)
    instrument: Literal["violin", "piano", "guitar"] = "violin"
    language: Literal["en", "zh"] = "en"
    preferred_provider: str = "auto"
    evidence: dict[str, Any] = Field(default_factory=dict)
    # --- tool-orchestration fields(新编排契约) ---
    practice_data: PracticeData | None = None
    session_id: str | None = Field(default=None, max_length=64)


class MaestroSessionRequest(BaseModel):
    """Session creation body (label only — data arrives via /feedback).

    ZH: 会话创建体(仅标签 — 实测数据经 /feedback 提交, 会话不存原始数据)。
    """

    label: str = Field(default="", max_length=200)


class MaestroChatRequest(BaseModel):
    """Reserved Qwen chat body (same evidence attachment as /feedback).

    ZH: 预留 Qwen 对话体; GPU 上线后由该入口入队, 当前仅做能力检测。
    """

    question: str = Field(min_length=1, max_length=2000)
    language: Literal["en", "zh"] = "en"
    practice_data: PracticeData | None = None


# ---------------------------------------------------------------------------
# Tool orchestration (deterministic, whitelist-enforced)
# 工具编排(确定性, 白名单强制)
# ---------------------------------------------------------------------------
def _resolve_tools(tools: list[str] | None) -> list[str] | None:
    """Validate an explicit tool list against the whitelist (ValueError → 422).

    ZH: 校验显式工具列表; 白名单之外的名称抛 ValueError(端点层 422)。
        None 表示 auto(按数据齐备自动选择)。
    """
    if tools is None:
        return None
    seen: list[str] = []
    for name in tools:
        if name not in ALLOWED_TOOLS:
            raise ValueError(
                f"tool {name!r} not in whitelist; allowed: {sorted(ALLOWED_TOOLS)}"
            )
        if name not in seen:
            seen.append(name)
    return [t for t in TOOL_ORDER if t in seen]


def _run_tools(pd: PracticeData, instrument: str,
               tools: list[str] | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run whitelisted tools in fixed order; every outcome recorded honestly.

    EN: Returns (evidence, tools_called). A tool with no matching input data is
        "skipped" (not an error); an engine-level validation failure is recorded
        per item as status="error" with the verbatim reason — nothing fabricated.
    ZH: 返回 (evidence, tools_called)。无对应输入数据的工具记 "skipped"(非
        错误); 引擎侧校验失败逐项记 status="error" 并原样记录原因 — 不编造。
    """
    selected = tools if tools is not None else list(TOOL_ORDER)  # auto = 全部候选
    evidence: dict[str, Any] = {
        "tools": {},
        # 顶层输入画像(节奏维度从这里取真实起始点, 不依赖任何工具的成功状态)
        # Top-level input profile (rhythm reads real onsets here, independent
        # of any tool's success state).
        "inputs": {
            "n_pitch_series": len(pd.pitch_series),
            "n_score_notes": len(pd.score_notes),
            "onsets_unique_beats": sorted({n.onset_beats for n in pd.score_notes}),
            "has_acoustics": pd.acoustics is not None,
        },
    }
    tools_called: list[dict[str, Any]] = []

    # --- Tool 1: expression_analyze(揉弦/音准/滑音 — 真实端点函数) ---
    if "expression_analyze" in selected:
        if not pd.pitch_series:
            _record(tools_called, evidence, "expression_analyze", "skipped",
                    "no pitch_series provided")
        else:
            notes_out: list[dict[str, Any]] = []
            n_ok = 0
            for i, series in enumerate(pd.pitch_series):
                entry: dict[str, Any] = {
                    "index": i,
                    "note_id": series.note_id or f"note_{i}",
                    "ref_hz": series.ref_hz,
                }
                try:
                    result = expression_analyze_endpoint(ExpressionAnalyzeRequest(
                        f0_hz=series.f0_hz, times=series.times, ref_hz=series.ref_hz))
                except (ValueError, HTTPException) as exc:
                    # 引擎语义校验失败(非递增 times / 非正 f0 等)原样记录
                    # Engine-side semantic failure recorded verbatim (413/422).
                    entry["status"] = "error"
                    detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                    entry["error"] = str(detail)
                    notes_out.append(entry)
                    continue
                n_ok += 1
                entry["status"] = "ok"
                entry["engine"] = result.engine
                # 大数组(cents_series/steady_cents)不回显 — 证据只存标量结论
                # Large arrays are NOT echoed — evidence keeps scalar verdicts.
                entry["n_frames"] = result.n_frames
                entry["n_steady_frames"] = result.n_steady_frames
                entry["steady_start_sec"] = result.steady_start_sec
                entry["steady_end_sec"] = result.steady_end_sec
                entry["pitch_center_cents"] = _r4(result.pitch_center_cents)
                entry["pitch_center_hz"] = _r4(result.pitch_center_hz)
                entry["cents_rms"] = _r4(result.cents_rms)
                entry["cents_rms_about_center"] = _r4(result.cents_rms_about_center)
                entry["vibrato_detected"] = result.vibrato_detected
                entry["vibrato_rate_hz"] = _r4(result.vibrato_rate_hz)
                entry["vibrato_extent_cents"] = _r4(result.vibrato_extent_cents)
                entry["glide_detected"] = result.glide_detected
                entry["glide_direction"] = result.glide_direction
                entry["glide_net_cents"] = _r4(result.glide_net_cents)
                entry["engine_notes"] = list(result.notes)
                notes_out.append(entry)
            _record(tools_called, evidence, "expression_analyze", "ok",
                    f"{n_ok}/{len(pd.pitch_series)} series analyzed",
                    notes=notes_out, n_ok=n_ok, n_input=len(pd.pitch_series))

    # --- Tool 2: arrange(编配建议 — 真实端点函数) ---
    if "arrange" in selected:
        if not pd.score_notes:
            _record(tools_called, evidence, "arrange", "skipped",
                    "no score_notes provided")
        else:
            try:
                result = arrange_endpoint(ArrangeRequest(
                    notes=[ArrangeNoteIn(**n.model_dump()) for n in pd.score_notes],
                    target=instrument,   # Literal 由 pydantic 保证合法
                ))
            except (ValueError, HTTPException) as exc:
                detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
                _record(tools_called, evidence, "arrange", "error", str(detail))
            else:
                unplayable = [
                    {"input_index": n.get("input_index"),
                     "midi_original": n.get("midi_original"),
                     "reason": n.get("reason")}
                    for n in result.get("notes", []) if n.get("unplayable")
                ][:16]   # 明细截断到 16 条, 计数仍取全量 / cap detail, keep full count
                annotated = [
                    {k: n.get(k) for k in
                     ("input_index", "midi_original", "midi_arranged", "pitch_name",
                      "onset_beats", "dur_beats", "octave_shift", "unplayable")}
                    for n in result.get("notes", [])[:32]
                ]
                _record(tools_called, evidence, "arrange", "ok",
                        f"target={instrument} n_notes={result.get('n_notes')}",
                        engine=result.get("engine"), target=result.get("target"),
                        method=result.get("method"), n_notes=result.get("n_notes"),
                        transposed_count=result.get("transposed_count"),
                        n_unplayable=result.get("n_unplayable"),
                        total_cost=result.get("total_cost"),
                        fidelity=result.get("fidelity"),
                        unplayable=unplayable, notes_annotated=annotated)

    # --- Tool 3: acoustics_ingest(校验 + 提取客户端 audiotools 结果) ---
    if "acoustics_ingest" in selected:
        if pd.acoustics is None:
            _record(tools_called, evidence, "acoustics_ingest", "skipped",
                    "no acoustics payload provided")
        else:
            ingested = _ingest_acoustics(pd.acoustics)
            if ingested is None:
                _record(tools_called, evidence, "acoustics_ingest", "error",
                        "no recognized audiotools/analyze fields in payload")
            else:
                _record(tools_called, evidence, "acoustics_ingest", "ok",
                        "audiotools result ingested (scalars only)",
                        source="audiotools.analyze", acoustics=ingested,
                        disclaimer=pd.acoustics.get("disclaimer"))

    return evidence, tools_called


def _record(tools_called: list[dict[str, Any]], evidence: dict[str, Any],
            tool: str, status: str, reason: str, **payload: Any) -> None:
    """Append one honest tool record to both summaries.

    ZH: 向工具调用摘要与证据树各写入一条如实记录。
    """
    tools_called.append({"tool": tool, "status": status, "reason": reason})
    entry: dict[str, Any] = {"status": status, "reason": reason, **payload}
    evidence["tools"][tool] = entry


def _ingest_acoustics(ac: dict[str, Any]) -> dict[str, Any] | None:
    """Extract finite scalars from an audiotools analyze result (arrays dropped).

    EN: Returns None when the payload carries no recognized field, so callers
        record an honest error instead of pretending the acoustics were used.
    ZH: 从 audiotools analyze 结果中提取有限标量(数组一律丢弃); 无认可字段
        返回 None, 由调用方如实记 error 而非伪称使用了声学数据。
    """
    out: dict[str, Any] = {}
    for key in _ACOUSTICS_SCALARS:
        if key in ac and isinstance(ac[key], (int, float)) and not isinstance(ac[key], bool):
            val = float(ac[key])
            out[key] = _r4(val if math.isfinite(val) else None)
    tuning = ac.get("tuning")
    if isinstance(tuning, dict):
        t_out: dict[str, Any] = {}
        for key in _ACOUSTICS_TUNING_KEYS:
            if key in tuning:
                val = tuning[key]
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    fval = float(val)
                    t_out[key] = _r4(fval if math.isfinite(fval) else None)
                elif isinstance(val, str):
                    t_out[key] = val
        if t_out:
            out["tuning"] = t_out
    decay = ac.get("decay")
    if isinstance(decay, dict):
        d_out: dict[str, Any] = {}
        for key in _ACOUSTICS_DECAY_KEYS:
            if key in decay and isinstance(decay[key], (int, float)) \
                    and not isinstance(decay[key], bool):
                fval = float(decay[key])
                d_out[key] = _r4(fval if math.isfinite(fval) else None)
        if d_out:
            out["decay"] = d_out
    return out or None


def _r4(value: float | None) -> float | None:
    """Round for JSON stability (None passes through) / 四舍五入保证输出稳定。"""
    return None if value is None else round(float(value), 4)


# ---------------------------------------------------------------------------
# Rules-engine feedback + plan (deterministic; only measured numbers cited)
# 规则引擎反馈与练习计划(确定性; 只引用实测数值)
# ---------------------------------------------------------------------------
def _rules_feedback(evidence: dict[str, Any], instrument: str) -> tuple[
        list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic teaching feedback + practice plan from tool evidence.

    EN: Every number in every message comes from `evidence`; thresholds come
        from engine constants (see evidence["thresholds"] for the exact values
        used, so clients can audit the rules).
    ZH: 每条文案中的数值全部取自 evidence; 阈值全部来自引擎常量(见
        evidence["thresholds"], 供客户端审计规则)。
    """
    feedback: list[dict[str, Any]] = []
    plan: list[dict[str, Any]] = []
    tools = evidence["tools"]
    exp = tools.get("expression_analyze", {})
    arr = tools.get("arrange", {})
    aco = tools.get("acoustics_ingest", {})

    # --- 音准 / Intonation (expression_analyze) ------------------------------
    centers = [
        (n["note_id"], n["pitch_center_cents"])
        for n in exp.get("notes", [])
        if n.get("status") == "ok" and n.get("pitch_center_cents") is not None
    ]
    if centers:
        mean_center = sum(c for _, c in centers) / len(centers)
        mean_abs_center = abs(mean_center)
        band = intonation_band(mean_abs_center)
        worst_id, worst_c = max(centers, key=lambda t: abs(t[1]))
        severity = "good" if band in ("excellent", "good") else (
            "info" if band == "developing" else "warning")
        feedback.append({
            "dimension": "intonation",
            "severity": severity,
            "metrics": {
                "n_notes": len(centers),
                "mean_center_cents": _r4(mean_center),
                "mean_abs_center_cents": _r4(mean_abs_center),
                "worst_note_id": worst_id,
                "worst_abs_center_cents": _r4(abs(worst_c)),
                "band": band,
            },
            "message_en": (
                f"Intonation band {band} across {len(centers)} analyzed note(s): "
                f"mean pitch-center {mean_center:+.1f} cents, worst note "
                f"'{worst_id}' at {worst_c:+.1f} cents "
                f"(bands: <=5 excellent, <=15 good, <=30 developing)."
            ),
            "message_zh": (
                f"音准等级 {band}(共分析 {len(centers)} 个音符): 平均音高中心 "
                f"{mean_center:+.1f} 音分, 最大偏差音符 '{worst_id}' 为 "
                f"{worst_c:+.1f} 音分(分级: ≤5 极佳, ≤15 良好, ≤30 建立中)。"
            ),
        })
        if band in ("developing", "needs_work"):
            drill = ("drone-intonation" if mean_center > 0 else "slow-scale-lock")
            bpm = DRILL_BPM_DRONE if mean_center > 0 else DRILL_BPM_SCALE
            plan.append({
                "id": drill,
                "dimension": "intonation",
                "title_en": ("Open-String Drone Calibration" if mean_center > 0
                             else "Slow Scale Pitch Lock"),
                "title_zh": ("空弦持续音音准校准" if mean_center > 0
                             else "慢速音阶音准锁定"),
                "minutes": PLAN_MINUTES_DEFAULT,
                "tempo_bpm": bpm,
                "reason_en": (f"Mean center {mean_center:+.1f} cents (band "
                              f"{band}) on {instrument}."),
                "reason_zh": f"{instrument} 平均音高中心 {mean_center:+.1f} 音分(等级 {band})。",
            })

    # --- 揉弦 / Vibrato (expression_analyze) ---------------------------------
    vib_ok = [n for n in exp.get("notes", []) if n.get("status") == "ok"]
    vib_detected = [n for n in vib_ok if n.get("vibrato_detected")]
    vib_adequate = [
        n for n in vib_ok
        if n.get("n_steady_frames", 0) >= VIBRATO_MIN_STEADY_FRAMES
        and n.get("steady_start_sec") is not None and n.get("steady_end_sec") is not None
        and (n["steady_end_sec"] - n["steady_start_sec"]) >= VIBRATO_MIN_STEADY_SEC
    ]
    if vib_detected:
        rates = [n["vibrato_rate_hz"] for n in vib_detected if n["vibrato_rate_hz"] is not None]
        extents = [n["vibrato_extent_cents"] for n in vib_detected
                   if n["vibrato_extent_cents"] is not None]
        mean_rate = sum(rates) / len(rates) if rates else None
        mean_extent = sum(extents) / len(extents) if extents else None
        feedback.append({
            "dimension": "vibrato",
            "severity": "good",
            "metrics": {
                "n_detected": len(vib_detected),
                "n_analyzed": len(vib_ok),
                "mean_rate_hz": _r4(mean_rate),
                "mean_extent_cents": _r4(mean_extent),
                "engine_gate_hz": [VIBRATO_RATE_MIN_HZ, VIBRATO_RATE_MAX_HZ],
                "engine_gate_extent_cents": VIBRATO_MIN_EXTENT_CENTS,
            },
            "message_en": (
                f"Vibrato detected on {len(vib_detected)}/{len(vib_ok)} note(s): "
                f"mean rate {mean_rate:.1f} Hz (engine band "
                f"{VIBRATO_RATE_MIN_HZ}-{VIBRATO_RATE_MAX_HZ} Hz), mean extent "
                f"{mean_extent:.0f} cents (gate >{VIBRATO_MIN_EXTENT_CENTS:.0f})."
            ),
            "message_zh": (
                f"{len(vib_detected)}/{len(vib_ok)} 个音符检出揉弦: 平均频率 "
                f"{mean_rate:.1f} Hz(引擎带 {VIBRATO_RATE_MIN_HZ}-{VIBRATO_RATE_MAX_HZ} Hz),"
                f" 平均幅度 {mean_extent:.0f} 音分(门限 >{VIBRATO_MIN_EXTENT_CENTS:.0f})。"
            ),
        })
        plan.append({
            "id": "vibrato-evening",
            "dimension": "vibrato",
            "title_en": "Rhythmic Vibrato Pulses (4 per beat)",
            "title_zh": "节奏化揉弦脉动(每拍 4 次)",
            "minutes": PLAN_MINUTES_DEFAULT,
            "tempo_bpm": DRILL_BPM_VIBRATO,
            "reason_en": (f"Measured mean rate {mean_rate:.1f} Hz / extent "
                          f"{mean_extent:.0f} cents — even out cycle timing."),
            "reason_zh": (f"实测平均频率 {mean_rate:.1f} Hz / 幅度 "
                          f"{mean_extent:.0f} 音分 — 稳定周期均匀性。"),
        })
    elif vib_adequate:
        feedback.append({
            "dimension": "vibrato",
            "severity": "info",
            "metrics": {
                "n_detected": 0,
                "n_analyzed": len(vib_ok),
                "engine_gate_hz": [VIBRATO_RATE_MIN_HZ, VIBRATO_RATE_MAX_HZ],
                "engine_gate_extent_cents": VIBRATO_MIN_EXTENT_CENTS,
            },
            "message_en": (
                f"No vibrato detected on {len(vib_adequate)} steady note(s) long "
                f"enough to test (engine gates: peak in "
                f"{VIBRATO_RATE_MIN_HZ}-{VIBRATO_RATE_MAX_HZ} Hz and extent >"
                f"{VIBRATO_MIN_EXTENT_CENTS:.0f} cents)."
            ),
            "message_zh": (
                f"{len(vib_adequate)} 个足够长的稳态音符未检出揉弦(引擎门限: 主峰 "
                f"{VIBRATO_RATE_MIN_HZ}-{VIBRATO_RATE_MAX_HZ} Hz 且幅度 >"
                f"{VIBRATO_MIN_EXTENT_CENTS:.0f} 音分)。"
            ),
        })
        plan.append({
            "id": "vibrato-intro",
            "dimension": "vibrato",
            "title_en": "Vibrato Introduction at 72 BPM",
            "title_zh": "揉弦入门(72 BPM)",
            "minutes": PLAN_MINUTES_DEFAULT,
            "tempo_bpm": DRILL_BPM_VIBRATO,
            "reason_en": "Steady notes long enough to test carried no in-band vibrato.",
            "reason_zh": "足够测试的稳态音符均未检出带内揉弦。",
        })

    # --- 滑音 / Glide (expression_analyze) -----------------------------------
    glides = [n for n in exp.get("notes", [])
              if n.get("status") == "ok" and n.get("glide_detected")]
    if glides:
        parts = ", ".join(
            f"{n['note_id']} {n.get('glide_direction')} "
            f"{abs(n.get('glide_net_cents') or 0.0):.0f}c"
            for n in glides[:8])
        feedback.append({
            "dimension": "glide",
            "severity": "info",
            "metrics": {
                "n_glides": len(glides),
                "engine_gate_cents": GLIDE_MIN_NET_CENTS,
                "details": [
                    {"note_id": n["note_id"], "direction": n.get("glide_direction"),
                     "net_cents": n.get("glide_net_cents")} for n in glides[:8]
                ],
            },
            "message_en": (
                f"Start glide(s) detected (net change >{GLIDE_MIN_NET_CENTS:.0f} "
                f"cents): {parts}. Keep them intentional — rehearse the landing "
                "note against an open string so the arrival pitch is exact."
            ),
            "message_zh": (
                f"检出起音滑音(净变化 >{GLIDE_MIN_NET_CENTS:.0f} 音分): {parts}。"
                "请让滑音保持刻意 — 对空弦预听落点音, 确保到达音高准确。"
            ),
        })

    # --- 节奏 / Rhythm (from score_notes onsets — measured, not assumed) ------
    onset_list = (evidence.get("inputs") or {}).get("onsets_unique_beats") or []
    if len(onset_list) >= 2:
        iois = [b - a for a, b in zip(onset_list, onset_list[1:])]
        mean_ioi = sum(iois) / len(iois)
        grid_hits = sum(
            1 for o in onset_list
            if abs(o / RHYTHM_GRID_STEP_BEATS
                   - round(o / RHYTHM_GRID_STEP_BEATS)) * RHYTHM_GRID_STEP_BEATS
            <= RHYTHM_GRID_TOL_BEATS
        )
        grid_ratio = grid_hits / len(onset_list)
        feedback.append({
            "dimension": "rhythm",
            "severity": "good" if grid_ratio >= 1.0 else "info",
            "metrics": {
                "n_onsets": len(onset_list),
                "mean_ioi_beats": _r4(mean_ioi),
                "min_ioi_beats": _r4(min(iois)),
                "grid_step_beats": RHYTHM_GRID_STEP_BEATS,
                "grid_tolerance_beats": RHYTHM_GRID_TOL_BEATS,
                "grid_aligned_ratio": _r4(grid_ratio),
            },
            "message_en": (
                f"Score rhythm measured over {len(onset_list)} distinct onsets: "
                f"mean inter-onset interval {mean_ioi:.2f} beats; "
                f"{grid_hits}/{len(onset_list)} onsets align to the "
                f"{RHYTHM_GRID_STEP_BEATS}-beat grid (±{RHYTHM_GRID_TOL_BEATS})."
            ),
            "message_zh": (
                f"乐谱节奏实测({len(onset_list)} 个独立起始点): 平均相邻间隔 "
                f"{mean_ioi:.2f} 拍; {grid_hits}/{len(onset_list)} 个起始点对齐 "
                f"{RHYTHM_GRID_STEP_BEATS} 拍网格(±{RHYTHM_GRID_TOL_BEATS})。"
            ),
        })
        if grid_ratio < 1.0:
            plan.append({
                "id": "metronome-grid",
                "dimension": "rhythm",
                "title_en": "Metronome Grid Alignment",
                "title_zh": "节拍器网格对齐",
                "minutes": PLAN_MINUTES_DEFAULT,
                "tempo_bpm": None,
                "reason_en": (f"{grid_hits}/{len(onset_list)} onsets off the "
                              f"{RHYTHM_GRID_STEP_BEATS}-beat grid."),
                "reason_zh": (f"{grid_hits}/{len(onset_list)} 个起始点未对齐 "
                              f"{RHYTHM_GRID_STEP_BEATS} 拍网格。"),
            })

    # --- 编配 / Arrangement (arrange) ----------------------------------------
    if arr.get("status") == "ok":
        n_unplayable = arr.get("n_unplayable") or 0
        transposed = arr.get("transposed_count") or 0
        fidelity = arr.get("fidelity") or {}
        feedback.append({
            "dimension": "arrangement",
            "severity": "good" if n_unplayable == 0 else "warning",
            "metrics": {
                "target": arr.get("target"),
                "method": arr.get("method"),
                "n_notes": arr.get("n_notes"),
                "n_unplayable": n_unplayable,
                "transposed_count": transposed,
                "pitch_ratio": (fidelity or {}).get("pitch_ratio"),
                "rhythm_ratio": (fidelity or {}).get("rhythm_ratio"),
            },
            "message_en": (
                f"Arrangement for {arr.get('target')} via {arr.get('method')}: "
                f"{arr.get('n_notes')} note(s), {n_unplayable} unplayable, "
                f"{transposed} octave-transposed; score fidelity "
                f"pitch {(fidelity or {}).get('pitch_ratio')}, "
                f"rhythm {(fidelity or {}).get('rhythm_ratio')}."
            ),
            "message_zh": (
                f"{arr.get('target')} 编配({arr.get('method')}): 共 "
                f"{arr.get('n_notes')} 音符, {n_unplayable} 个不可演奏, "
                f"{transposed} 个八度移调; 原谱保真度 音高 "
                f"{(fidelity or {}).get('pitch_ratio')} / 节奏 "
                f"{(fidelity or {}).get('rhythm_ratio')}。"
            ),
        })
        if n_unplayable > 0:
            reasons = ", ".join(
                f"#{u.get('input_index')} ({u.get('reason')})"
                for u in (arr.get("unplayable") or [])[:8])
            feedback.append({
                "dimension": "arrangement",
                "severity": "warning",
                "metrics": {"n_unplayable": n_unplayable,
                            "detail_capped_at": 16},
                "message_en": f"Unplayable notes need simplification: {reasons}.",
                "message_zh": f"存在不可演奏音符需简化处理: {reasons}。",
            })
            plan.append({
                "id": "simplify-unplayable",
                "dimension": "arrangement",
                "title_en": "Simplify Unplayable Passages",
                "title_zh": "简化不可演奏段落",
                "minutes": PLAN_MINUTES_DEFAULT,
                "tempo_bpm": None,
                "reason_en": f"{n_unplayable} note(s) flagged unplayable by the solver audit.",
                "reason_zh": f"求解器审计标记 {n_unplayable} 个音符不可演奏。",
            })

    # --- 声学 / Acoustics (ingested audiotools result) ------------------------
    if aco.get("status") == "ok":
        ac = aco.get("acoustics") or {}
        tuning = ac.get("tuning") or {}
        dev = tuning.get("deviation_cents")
        if dev is not None:
            band = intonation_band(abs(dev))
            feedback.append({
                "dimension": "acoustics",
                "severity": "good" if band in ("excellent", "good") else (
                    "info" if band == "developing" else "warning"),
                "metrics": {"tuning_deviation_cents": dev,
                            "band": band,
                            "ref_hz": tuning.get("ref_hz")},
                "message_en": (
                    f"Recording tuning deviation {dev:+.1f} cents vs "
                    f"{tuning.get('ref_hz')} Hz reference (band {band})."
                ),
                "message_zh": (
                    f"录音调音偏差 {dev:+.1f} 音分(参考 {tuning.get('ref_hz')} Hz,"
                    f" 等级 {band})。"
                ),
            })
        snr = ac.get("snr_db")
        if snr is not None:
            feedback.append({
                "dimension": "acoustics",
                "severity": "good" if snr >= SNR_HINT_LOW_DB else "info",
                "metrics": {"snr_db": snr, "hint_low_db": SNR_HINT_LOW_DB},
                "message_en": (
                    f"Recording SNR {snr:.1f} dB"
                    + (" — clean enough for pitch analysis."
                       if snr >= SNR_HINT_LOW_DB else
                       f" — below the {SNR_HINT_LOW_DB:.0f} dB teaching hint; "
                       "move closer / reduce background noise for reliable cents.")
                ),
                "message_zh": (
                    f"录音信噪比 {snr:.1f} dB"
                    + (" — 足以支撑音高分析。" if snr >= SNR_HINT_LOW_DB else
                       f" — 低于 {SNR_HINT_LOW_DB:.0f} dB 教学提示线; 建议靠近麦克风"
                       "并降低环境噪声, 以保证音分测量可靠。")
                ),
            })

    # --- 无可测证据时的诚实缺省 / Honest default when nothing measurable -----
    if not feedback:
        feedback.append({
            "dimension": "input",
            "severity": "info",
            "metrics": {},
            "message_en": (
                "No measurable evidence was attached (all tools skipped or errored). "
                "Provide pitch_series / score_notes / an audiotools analyze result "
                "so feedback can cite exact measurements."
            ),
            "message_zh": (
                "未附带可测量证据(所有工具被跳过或失败)。请提供 pitch_series / "
                "score_notes / audiotools 分析结果, 反馈才能引用确切测量值。"
            ),
        })

    return feedback, plan


# ---------------------------------------------------------------------------
# Endpoints
# 端点
# ---------------------------------------------------------------------------
@router.post("/session")
def create_session(req: MaestroSessionRequest) -> dict[str, Any]:
    """Create a teaching session (in-memory, capped; 409 when full).

    ZH: 创建教学会话(纯内存, 有上限; 满额 409)。
    """
    try:
        sid = MANAGER.create(req.label)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "session_id": sid,
        "created_at": MANAGER.get(sid).created_at,
        "label": req.label,
        "mode": "rules_engine",
        "max_turns_per_session": MAX_TURNS_PER_SESSION,
        "qwen_available": _qwen_ready(),
    }


@router.delete("/session/{session_id}")
def close_session(session_id: str) -> dict[str, Any]:
    """Close (drop) a session; unknown id → 404. ZH: 关闭会话; 不存在 404。"""
    try:
        MANAGER.close(session_id)
    except MaestroSessionError as exc:
        raise HTTPException(
            status_code=404, detail=f"unknown session_id: {session_id}") from exc
    return {"session_id": session_id, "closed": True}


@router.post("/feedback")
def maestro_feedback(req: MaestroFeedbackRequest) -> dict[str, Any]:
    """Deterministic tool orchestration + rules feedback (or legacy coach).

    ZH: 确定性工具编排 + 规则式教学反馈; 只带 question 时走既有证据教练契约。
        会话存在性先行校验(404), 轮次超限 409, 非法工具 422。
    """
    if req.session_id is not None:
        try:
            MANAGER.get(req.session_id)
        except MaestroSessionError as exc:
            raise HTTPException(
                status_code=404,
                detail=f"unknown session_id: {req.session_id}") from exc

    if req.practice_data is not None:
        pd = req.practice_data
        try:
            tools = _resolve_tools(pd.tools)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        evidence, tools_called = _run_tools(pd, req.instrument, tools)
        evidence["thresholds"] = {
            "intonation_band_cents": [5.0, 15.0, 30.0],   # engines/acoustic/feedback.py
            "vibrato_rate_hz": [VIBRATO_RATE_MIN_HZ, VIBRATO_RATE_MAX_HZ],
            "vibrato_extent_cents_min": VIBRATO_MIN_EXTENT_CENTS,
            "glide_net_cents_min": GLIDE_MIN_NET_CENTS,
            "snr_hint_low_db": SNR_HINT_LOW_DB,           # rules-engine convention
            "rhythm_grid_step_beats": RHYTHM_GRID_STEP_BEATS,
            "rhythm_grid_tolerance_beats": RHYTHM_GRID_TOL_BEATS,
        }
        feedback, plan = _rules_feedback(evidence, req.instrument)
        response: dict[str, Any] = {
            "source": "rules_engine",
            "provider_used": "rules_engine",
            "evidence": evidence,
            "feedback": feedback,
            "plan": plan,
            "tools_called": tools_called,
            "qwen_available": _qwen_ready(),
            "requested_provider": req.preferred_provider,
            "instrument": req.instrument,
        }
        if req.session_id is not None:
            turn = {
                "index": len(MANAGER.get(req.session_id).turns) + 1,
                "tools_called": tools_called,
                "n_feedback": len(feedback),
                "n_plan": len(plan),
                "dimensions": [f.get("dimension") for f in feedback],
            }
            try:
                MANAGER.record_turn(req.session_id, turn)
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            response["session_id"] = req.session_id
            response["turn_index"] = turn["index"]
        return response

    # --- 既有 Maestro 对话页契约(保持不变) / Legacy chat contract, unchanged ---
    if req.question is None:
        raise HTTPException(
            status_code=422,
            detail="provide practice_data (tool orchestration) or question "
                   "(evidence-grounded coach)",
        )
    return get_model_gateway().evidence_grounded_coach(
        evidence=req.evidence,
        question=req.question,
        instrument=req.instrument,
        language=req.language,
        preferred_provider=req.preferred_provider,
    )


@router.post("/chat")
def maestro_chat(req: MaestroChatRequest) -> dict[str, Any]:
    """Reserved Qwen2.5-Omni entry — 409 + rules fallback hint until GPU ready.

    EN: Capability check only while the GPU worker is offline. When preflight
        becomes ready this endpoint hands the request to the adapter (which
        enqueues a GPU job) — no text is fabricated here in either branch.
    ZH: Qwen2.5-Omni 预留入口 — GPU worker 上线前仅做能力检测并返回 409 +
        规则式降级提示; 就绪后交给适配器入队 GPU 任务。两个分支都不伪造文本。
    """
    gateway = get_model_gateway()
    preflight = gateway.qwen.preflight()
    if preflight.status != "ready":
        raise HTTPException(
            status_code=409,
            detail={
                "error": "qwen_unavailable",
                "detail": preflight.detail,
                "fallback_source": "rules_engine",
                "fallback_en": (
                    "Qwen2.5-Omni GPU is not available on this host. Use "
                    "POST /api/v1/maestro/feedback with practice_data for "
                    "deterministic rules-engine teaching feedback instead."
                ),
                "fallback_zh": (
                    "当前主机 Qwen2.5-Omni GPU 不可用。请改用 POST "
                    "/api/v1/maestro/feedback(携带 practice_data)获取确定性"
                    "规则式教学反馈。"
                ),
            },
        )
    evidence: dict[str, Any] = (
        req.practice_data.model_dump() if req.practice_data is not None else {})
    return gateway.qwen.generate_coaching(
        evidence=evidence, question=req.question, language=req.language)


def _qwen_ready() -> bool:
    """Cheap gateway capability probe (preflight = env/path/CUDA check).

    ZH: 低成本能力探测(preflight 只查环境变量/权重目录/CUDA), 供 UI 如实
        标注模式横幅。
    """
    return get_model_gateway().qwen.preflight().status == "ready"
