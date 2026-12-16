/**
 * Academy 练习计划面板 (V1.0 Round 5, Agent AA).
 *
 * EN: Practice-plan panel on top of the rules-engine backend
 *     (/api/v1/academy/plans). Tasks are generated ONLY from real
 *     measurements supplied via props (from Performance Intelligence /
 *     Motion analyses); every rendered task shows its evidence line
 *     (measurement id / module / metric / value / segment) so the
 *     generation rationale stays auditable. Honest three-state UI:
 *     empty (guidance), loading, error (with real HTTP detail) — and an
 *     explicit honest disclaimer whenever a backend is not configured or a
 *     request fails. No mock data anywhere.
 *
 * ZH: Academy 练习计划面板, 走规则引擎后端(/api/v1/academy/plans)。任务只
 *     从 props 传入的真实测量(来自 Performance Intelligence / Motion 分析)
 *     生成; 每条任务展示其证据行(测量 ID / 模块 / 指标 / 数值 / 片段),
 *     生成依据可审计。诚实三态 UI: 空态(引导) / 加载 / 错误(含真实 HTTP
 *     详情), 未配置后端或请求失败时如实标注; 全程无 Mock 数据。
 */
import { useState } from 'react'
import {
  AcademyApiError,
  createPlan,
  exportPlanJson,
  exportPlanMarkdown,
  type AcademyMeasurementInput,
  type AcademyPlanResponse,
  type AcademyTask,
} from './academyClient'

export interface PracticePlanPanelProps {
  lang: 'zh' | 'en'
  /** Real measurements (already measured) used to seed tasks / 用于生成任务的真实测量。 */
  measurements?: AcademyMeasurementInput[]
  defaultGoalKind?: AcademyPlanResponse['goal_kind']
  /** Lock the goal kind (e.g. abrsm_exam on ExamAcademy) / 锁定计划类型。 */
  lockGoalKind?: boolean
  testIdPrefix?: string
}

type LoadState = 'idle' | 'loading' | 'error' | 'done'

const KIND_LABELS: Record<AcademyPlanResponse['goal_kind'], { zh: string; en: string }> = {
  abrsm_exam: { zh: '备考 ABRSM 考级(平台自评)', en: 'ABRSM exam prep (self-assessment)' },
  intonation: { zh: '改善音准', en: 'Improve intonation' },
  rhythm: { zh: '稳定节奏', en: 'Steadier rhythm' },
  general: { zh: '综合练习', en: 'General practice' },
}

function fmtEvidence(t: AcademyTask, lang: 'zh' | 'en'): string {
  const ev = t.evidence[0]
  const loc = ev.segment_id
    ? lang === 'zh'
      ? `片段 ${ev.segment_id}`
      : `segment ${ev.segment_id}`
    : ev.timestamp != null
      ? lang === 'zh'
        ? `时刻 ${ev.timestamp.toFixed(1)}s`
        : `t=${ev.timestamp.toFixed(1)}s`
      : '-'
  const meas =
    lang === 'zh' ? `小节 ${ev.start_measure}` : `m. ${ev.start_measure}`
  return `${ev.measurement_id}: ${ev.module}/${ev.metric} = ${ev.value} · ${loc}${
    ev.start_measure != null ? ` · ${meas}` : ''
  }`
}

export function PracticePlanPanel(props: PracticePlanPanelProps) {
  const { lang, measurements = [], defaultGoalKind = 'general', lockGoalKind = false } = props
  const prefix = props.testIdPrefix ?? 'academy-plan'
  const [goalText, setGoalText] = useState('')
  const [goalKind, setGoalKind] = useState<AcademyPlanResponse['goal_kind']>(defaultGoalKind)
  const [grade, setGrade] = useState(5)
  const [plan, setPlan] = useState<AcademyPlanResponse | null>(null)
  const [state, setState] = useState<LoadState>('idle')
  const [errorMsg, setErrorMsg] = useState('')
  const [mdContent, setMdContent] = useState<string | null>(null)

  function humanError(e: unknown): string {
    if (e instanceof AcademyApiError) {
      return lang === 'zh' ? `后端错误(${e.status}): ${e.message}` : `Backend error (${e.status}): ${e.message}`
    }
    return lang === 'zh' ? `请求失败: ${String(e)}` : `Request failed: ${String(e)}`
  }

  async function submit() {
    setState('loading')
    setErrorMsg('')
    setMdContent(null)
    try {
      const body: Parameters<typeof createPlan>[0] = {
        goal_text: goalText,
        goal_kind: goalKind,
      }
      if (goalKind === 'abrsm_exam') body.grade = grade
      if (measurements.length > 0) body.measurements = measurements
      setPlan(await createPlan(body))
      setState('done')
    } catch (e) {
      setErrorMsg(humanError(e))
      setState('error')
    }
  }

  async function download(kind: 'md' | 'json') {
    if (!plan) return
    setErrorMsg('')
    try {
      if (kind === 'md') {
        const r = await exportPlanMarkdown(plan.plan_id)
        setMdContent(r.content)
      } else {
        const r = await exportPlanJson(plan.plan_id)
        const blob = new Blob([JSON.stringify(r, null, 2)], { type: 'application/json' })
        const a = document.createElement('a')
        a.href = URL.createObjectURL(blob)
        a.download = `${plan.plan_id}_tasks.json`
        a.click()
        URL.revokeObjectURL(a.href)
      }
    } catch (e) {
      setErrorMsg(humanError(e))
    }
  }

  const busy = state === 'loading'
  const hasTasks = plan !== null && plan.tasks.length > 0

  return (
    <section className="vs-panel" data-testid={`${prefix}-panel`}>
      <div className="vs-panel-head">
        <span>{lang === 'zh' ? '练习计划 · Practice Plan' : 'Practice Plan'}</span>
        <span className="tabular-metrics text-[11px] text-silver-meta">
          {lang === 'zh' ? '规则引擎 · 只基于真实测量' : 'rules engine · real measurements only'}
        </span>
      </div>
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-xs text-silver-meta">
            <span>{lang === 'zh' ? '练习目标' : 'Practice goal'}</span>
            <input
              data-testid={`${prefix}-goal`}
              value={goalText}
              onChange={(e) => setGoalText(e.target.value)}
              placeholder={lang === 'zh' ? '如: 备考 ABRSM 5 级' : 'e.g. ABRSM Grade 5 prep'}
              className="studio-input min-w-[220px] rounded-lg px-3 py-2 text-sm text-on-surface"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-silver-meta">
            <span>{lang === 'zh' ? '类型' : 'Kind'}</span>
            <select
              data-testid={`${prefix}-kind`}
              value={goalKind}
              disabled={lockGoalKind || busy}
              onChange={(e) => setGoalKind(e.target.value as AcademyPlanResponse['goal_kind'])}
              className="studio-input min-w-[180px] rounded-lg px-3 py-2 text-sm text-on-surface"
            >
              {(Object.keys(KIND_LABELS) as Array<keyof typeof KIND_LABELS>).map((k) => (
                <option key={k} value={k}>
                  {lang === 'zh' ? KIND_LABELS[k].zh : KIND_LABELS[k].en}
                </option>
              ))}
            </select>
          </label>
          {goalKind === 'abrsm_exam' && (
            <label className="flex flex-col gap-1 text-xs text-silver-meta">
              <span>{lang === 'zh' ? '级别(1-8)' : 'Grade (1-8)'}</span>
              <select
                data-testid={`${prefix}-grade`}
                value={grade}
                disabled={busy}
                onChange={(e) => setGrade(Number(e.target.value))}
                className="studio-input rounded-lg px-3 py-2 text-sm text-on-surface"
              >
                {[1, 2, 3, 4, 5, 6, 7, 8].map((g) => (
                  <option key={g} value={g}>{g}</option>
                ))}
              </select>
            </label>
          )}
          <button
            type="button"
            data-testid={`${prefix}-create`}
            onClick={() => void submit()}
            disabled={busy || goalText.trim().length === 0}
            className="rounded-lg border border-outline-variant/60 px-3 py-2 text-xs font-medium text-on-surface transition-colors hover:bg-outline-variant/20 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {busy
              ? lang === 'zh' ? '生成中…' : 'Generating…'
              : lang === 'zh' ? '创建计划' : 'Create plan'}
          </button>
        </div>

        <p className="text-[11px] leading-relaxed text-silver-meta" data-testid={`${prefix}-hint`}>
          {measurements.length > 0
            ? lang === 'zh'
              ? `将随计划提交 ${measurements.length} 条真实测量; 超阈值的测量才会生成任务。`
              : `${measurements.length} real measurement(s) will be submitted; only above-threshold ones generate tasks.`
            : lang === 'zh'
              ? '未附测量 — 将创建不带任务的计划(无测量则无任务, 不编造)。'
              : 'No measurements attached — the plan starts without tasks (no measurement, no task).'}
        </p>

        {/* 三态: 空态引导 / 加载 / 错误(含真实详情) — three honest states */}
        {state === 'idle' && (
          <p className="text-xs text-on-surface-variant" data-testid={`${prefix}-empty`}>
            {lang === 'zh'
              ? '尚无练习计划。填写目标后创建; 任务由规则引擎基于测量生成, 每条附证据。'
              : 'No plan yet. Set a goal and create one; tasks are generated by the rules engine, each with evidence.'}
          </p>
        )}
        {state === 'error' && (
          <p className="text-xs text-error" data-testid={`${prefix}-error`}>{errorMsg}</p>
        )}

        {plan && (
          <div className="space-y-2" data-testid={`${prefix}-result`}>
            <p className="text-[11px] leading-relaxed text-silver-meta">
              {lang === 'zh' ? plan.disclaimer_zh : plan.disclaimer_en}
            </p>
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-silver-meta">
              <span className="tabular-metrics">{plan.plan_id}</span>
              <span>·</span>
              <span>
                {lang === 'zh'
                  ? `${plan.tasks.length} 个任务 / ${plan.measurements.length} 条测量`
                  : `${plan.tasks.length} task(s) / ${plan.measurements.length} measurement(s)`}
              </span>
              <button
                type="button"
                data-testid={`${prefix}-export-md`}
                onClick={() => void download('md')}
                className="rounded border border-outline-variant/50 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-outline-variant/20"
              >
                {lang === 'zh' ? '导出 Markdown' : 'Export MD'}
              </button>
              <button
                type="button"
                data-testid={`${prefix}-export-json`}
                onClick={() => void download('json')}
                className="rounded border border-outline-variant/50 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-outline-variant/20"
              >
                {lang === 'zh' ? '导出 JSON' : 'Export JSON'}
              </button>
            </div>

            {!hasTasks && (
              <p className="text-xs text-on-surface-variant" data-testid={`${prefix}-tasks-empty`}>
                {lang === 'zh'
                  ? '暂无任务 — 提交的测量均未超阈值(或不曾附测量)。这是如实结果, 不编造任务。'
                  : 'No tasks — none of the submitted measurements exceeded thresholds (or none were attached). This is the honest result; nothing is invented.'}
              </p>
            )}
            {hasTasks && (
              <ul data-testid={`${prefix}-tasks`} className="space-y-1">
                {plan.tasks.map((t) => (
                  <li key={t.task_id} className="vs-hairline-row flex-wrap gap-x-3 gap-y-0.5 text-xs">
                    <span className="font-medium text-on-surface">
                      {lang === 'zh' ? t.title_zh : t.title_en}
                    </span>
                    <span className="tabular-metrics text-[11px] text-silver-meta">
                      D{t.difficulty_level} · {t.dimension}
                    </span>
                    <span className="tabular-metrics text-[11px] text-on-surface-variant">
                      {fmtEvidence(t, lang)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {mdContent && (
              <pre
                data-testid={`${prefix}-md`}
                className="vs-well max-h-64 overflow-auto whitespace-pre-wrap rounded-lg px-3 py-2 text-[11px] text-on-surface-variant"
              >{mdContent}</pre>
            )}
          </div>
        )}
        {errorMsg && state !== 'error' && (
          <p className="text-xs text-error">{errorMsg}</p>
        )}
      </div>
    </section>
  )
}
