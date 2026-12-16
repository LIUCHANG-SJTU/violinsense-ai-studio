/**
 * Music Academy backend client (V1.0 Round 5, Agent AA).
 *
 * EN: Thin typed fetch layer over /api/v1/academy. Every call uses the
 *     configured self-hosted backend base (getConfiguredApiBase, same
 *     resolution as the rest of the SPA). There is NO local mock fallback:
 *     when no backend is configured the callers show the honest
 *     "backend not configured" empty state instead of fake data.
 *
 * ZH: /api/v1/academy 的轻量类型化 fetch 层。全部调用使用与 SPA 其余部分
 *     一致的自托管后端基址(getConfiguredApiBase)。无任何本地 Mock 回退:
 *     未配置后端时, 调用方如实显示"未配置后端"空态, 不造假数据。
 */
import { getConfiguredApiBase } from '../../data/api'

/** One evidence record — mirrors backend academy_service.validate_evidence. */
export interface AcademyEvidence {
  measurement_id: string
  module: 'performance' | 'exam' | 'motion'
  metric: string
  value: number
  timestamp: number | null
  segment_id?: string
  start_beat?: number
  end_beat?: number
  start_measure?: number
  end_measure?: number
  label?: string
}

/** One generated practice task (rules engine, evidence-gated). */
export interface AcademyTask {
  task_id: string
  kind: 'intonation' | 'rhythm' | 'posture' | 'bow'
  dimension: string
  difficulty_level: number
  title_en: string
  title_zh: string
  segment_id?: string | null
  start_measure?: number | null
  end_measure?: number | null
  evidence: AcademyEvidence[]
  generated_by: 'rules_engine'
  reason_en: string
  reason_zh: string
}

export interface AcademyPlanResponse {
  plan_id: string
  goal_text: string
  goal_kind: 'abrsm_exam' | 'intonation' | 'rhythm' | 'general'
  grade: number | null
  created_at_iso: string
  tasks: AcademyTask[]
  measurements: AcademyEvidence[]
  generated_by: 'rules_engine'
  storage: 'in_memory_process_local'
  disclaimer_en: string
  disclaimer_zh: string
}

export interface AcademySuggestion {
  dimension: string
  severity: 'info' | 'warning'
  message_en: string
  message_zh: string
  evidence: AcademyEvidence[]
  source: 'rules_engine'
}

export interface AcademyExamSummary {
  module: 'exam'
  components: Record<string, number | null>
  scored_points: number
  possible_points: number
  is_complete: boolean
  band: string
  label_en: string
  label_zh: string
}

export interface AcademyReport {
  report_id: string
  created_at: number
  student_id: string | null
  plan_id: string | null
  module_status: Record<'performance' | 'exam' | 'motion', string>
  exam: AcademyExamSummary | null
  suggestions: AcademySuggestion[]
  error_segments: Array<{
    measurement_id: string
    metric: string
    value: number
    threshold: number
    segment_id?: string
    start_beat?: number
    end_beat?: number
    start_measure?: number
    end_measure?: number
    timestamp?: number | null
  }>
  n_measurements: number
  source: 'rules_engine'
  measurements?: AcademyEvidence[]
}

export type TrendResponse =
  | {
      metric: string
      module: string
      status: 'no_data'
      message_zh: string
      message_en: string
      points: []
    }
  | {
      metric: string
      module: string
      status: 'ok'
      n_points: number
      first_value: number
      last_value: number
      points: Array<{ timestamp: number; report_id: string; value: number }>
    }

/** One client-supplied measurement (must be a REAL analysis output). */
export interface AcademyMeasurementInput {
  measurement_id?: string
  module: 'performance' | 'exam' | 'motion'
  metric: string
  value: number
  timestamp?: number
  segment?: {
    segment_id: string
    start_beat?: number
    end_beat?: number
    start_measure?: number
    end_measure?: number
    label?: string
  }
}

export class AcademyApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  // 空基址 = 同源自托管(后端直接服务 SPA) — 相对路径 fetch; 纯浏览器本地
  // 模式下请求自然失败并进入错误态(诚实), 不做本地 Mock。
  // Empty base = same-origin self-host (backend serves the SPA) — relative
  // fetch; in pure browser-local mode requests simply fail into the error
  // state (honest), with no local mock.
  const apiBase = getConfiguredApiBase()
  const res = await fetch(`${apiBase}/api/v1/academy${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return handle<T>(res)
}

async function getJson<T>(path: string): Promise<T> {
  const apiBase = getConfiguredApiBase()
  const res = await fetch(`${apiBase}/api/v1/academy${path}`)
  return handle<T>(res)
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const j = (await res.json()) as { detail?: unknown }
      if (typeof j.detail === 'string') detail = j.detail
    } catch {
      // 非 JSON 错误体 — 保留状态码文案 / non-JSON error body — keep status text
    }
    throw new AcademyApiError(res.status, detail)
  }
  return (await res.json()) as T
}

export function createPlan(body: {
  goal_text: string
  goal_kind: AcademyPlanResponse['goal_kind']
  grade?: number | null
  measurements?: AcademyMeasurementInput[]
}): Promise<AcademyPlanResponse> {
  return postJson('/plans', body)
}

export function addMeasurements(
  planId: string,
  measurements: AcademyMeasurementInput[],
): Promise<{ plan_id: string; tasks: AcademyTask[]; n_measurements: number }> {
  return postJson(`/plans/${planId}/measurements`, { measurements })
}

export function createReport(body: {
  plan_id?: string | null
  student_id?: string | null
  measurements?: AcademyMeasurementInput[]
  exam?: Record<string, number | null> | null
  note?: string | null
}): Promise<AcademyReport> {
  return postJson('/reports', body)
}

export function fetchTrend(
  metric: string,
  module: 'performance' | 'exam' | 'motion' = 'performance',
  studentId?: string,
): Promise<TrendResponse> {
  const q = new URLSearchParams({ metric, module })
  if (studentId) q.set('student_id', studentId)
  return getJson(`/trend?${q.toString()}`)
}

export function exportPlanMarkdown(planId: string): Promise<{ format: 'md'; content: string }> {
  return getJson(`/plans/${planId}/export?format=md`)
}

export function exportPlanJson(planId: string): Promise<AcademyPlanResponse> {
  return getJson(`/plans/${planId}/export?format=json`)
}
