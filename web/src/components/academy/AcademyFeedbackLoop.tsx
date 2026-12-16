/**
 * Academy 反馈闭环面板 (V1.0 Round 5, Agent AA).
 *
 * EN: Closes the teaching loop: submits the CURRENT session's real
 *     measurements (from Performance Intelligence deep analysis) and/or the
 *     Exam Academy self-assessment to POST /academy/reports, then renders
 *     the unified report: per-module status (unmeasured modules are labeled
 *     honestly), evidence-backed suggestions, error segments localized back
 *     to score positions, and the saved-history trend. Every suggestion
 *     must cite evidence {module, metric, value, segment/timestamp} — the
 *     backend rejects anything else, and the UI renders exactly what the
 *     backend returned (no client-side embellishment, no mock).
 *
 * ZH: 反馈闭环: 把当前会话的真实测量(来自 Performance Intelligence 深度
 *     分析)与/或 Exam Academy 自评提交到 POST /academy/reports, 然后渲染
 *     统一报告: 各模块状态(未测模块如实标注)、带证据的建议、定位回乐谱
 *     位置的错误片段、以及已保存历史的趋势。每条建议必须引用证据
 *     {module, metric, value, segment/timestamp} — 后端会拒绝缺证据的
 *     内容, UI 只原样渲染后端返回(不做客户端加工, 无 Mock)。
 */
import { useState } from 'react'
import { createReport, type AcademyMeasurementInput, type AcademyReport } from './academyClient'
import { TrendPanel, humanError } from './TrendPanel'

export interface AcademyFeedbackLoopProps {
  lang: 'zh' | 'en'
  /** Real measurements from the current analysis (may be empty) / 当前分析的真实测量(可为空)。 */
  measurements: AcademyMeasurementInput[]
  /** Exam Academy components (null = not assessed) / Exam 自评分项(空 = 未评)。 */
  exam?: Record<string, number | null> | null
  studentId?: string
  note?: string
  testIdPrefix?: string
}

const MODULE_LABELS: Record<'performance' | 'exam' | 'motion', { zh: string; en: string }> = {
  performance: { zh: '表现力(音准/揉弦/滑音)', en: 'Performance (pitch/vibrato/glide)' },
  exam: { zh: '考级自评', en: 'Exam self-assessment' },
  motion: { zh: '姿态/运弓', en: 'Motion (posture/bow)' },
}

function evidenceLine(mod: string, metric: string, value: number, segmentId?: string,
                      timestamp?: number | null, lang: 'zh' | 'en' = 'zh'): string {
  const loc = segmentId
    ? lang === 'zh' ? `片段 ${segmentId}` : `segment ${segmentId}`
    : timestamp != null
      ? lang === 'zh' ? `时刻 ${timestamp.toFixed(1)}s` : `t=${timestamp.toFixed(1)}s`
      : '-'
  return `${mod}/${metric} = ${value} · ${loc}`
}

export function AcademyFeedbackLoop(props: AcademyFeedbackLoopProps) {
  const { lang, measurements, exam = null, studentId, note } = props
  const prefix = props.testIdPrefix ?? 'academy-loop'
  const [report, setReport] = useState<AcademyReport | null>(null)
  const [state, setState] = useState<'idle' | 'saving' | 'error' | 'done'>('idle')
  const [errorMsg, setErrorMsg] = useState('')
  const [trendKey, setTrendKey] = useState(0)

  const hasInput = measurements.length > 0 || (exam !== null && Object.values(exam).some((v) => v != null))

  async function save() {
    setState('saving')
    setErrorMsg('')
    try {
      const rep = await createReport({
        student_id: studentId ?? 'local_default',
        measurements,
        exam: exam ?? null,
        note: note ?? null,
      })
      setReport(rep)
      setTrendKey((k) => k + 1)
      setState('done')
    } catch (e) {
      setErrorMsg(humanError(e, lang))
      setState('error')
    }
  }

  return (
    <div className="space-y-3" data-testid={`${prefix}-panel`}>
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          data-testid={`${prefix}-save`}
          onClick={() => void save()}
          disabled={!hasInput || state === 'saving'}
          className="rounded-lg border border-outline-variant/60 px-3 py-2 text-xs font-medium text-on-surface transition-colors hover:bg-outline-variant/20 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {state === 'saving'
            ? lang === 'zh' ? '保存中…' : 'Saving…'
            : lang === 'zh' ? '保存本次练习报告' : 'Save practice report'}
        </button>
        {!hasInput && (
          <span className="text-[11px] text-silver-meta" data-testid={`${prefix}-no-input`}>
            {lang === 'zh'
              ? '尚无可保存的测量或自评 — 先完成深度分析(或录入考级分项)。空历史将如实显示"暂无数据"。'
              : 'No measurements or self-assessment to save yet — run a deep analysis (or enter exam components) first. Empty history honestly shows "no data".'}
          </span>
        )}
      </div>

      {state === 'error' && (
        <p className="text-xs text-error" data-testid={`${prefix}-error`}>{errorMsg}</p>
      )}

      {/* 趋势常驻(不只保存后): 空历史如实显示"暂无数据"。
          Trend always visible (not only after saving): empty history honestly
          shows the "no data" state. */}
      <div className="vs-well rounded-lg px-3 py-2" data-testid={`${prefix}-trend`}>
        <TrendPanel
          lang={lang}
          metric="mean_abs_center_cents"
          module="performance"
          studentId={studentId ?? 'local_default'}
          refreshKey={trendKey}
        />
      </div>

      {report && (
        <div className="space-y-2" data-testid={`${prefix}-report`}>
          {/* 模块状态: 未测模块如实标注 / per-module honesty */}
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px]" data-testid={`${prefix}-modules`}>
            {(Object.keys(report.module_status) as Array<keyof typeof report.module_status>).map((m) => (
              <span key={m} className={report.module_status[m] === 'measured' ? 'text-on-surface-variant' : 'text-silver-meta'}>
                {lang === 'zh' ? MODULE_LABELS[m].zh : MODULE_LABELS[m].en}
                {': '}
                {report.module_status[m] === 'measured'
                  ? lang === 'zh' ? '已测量' : 'measured'
                  : lang === 'zh' ? '未测量 — 无建议' : 'not measured — no suggestions'}
              </span>
            ))}
          </div>

          {report.exam && (
            <p className="text-[11px] leading-relaxed text-silver-meta" data-testid={`${prefix}-exam`}>
              {lang === 'zh'
                ? `${lang === 'zh' ? '考级自评' : 'Exam'}: ${report.exam.scored_points}/${report.exam.possible_points} · ${report.exam.label_zh}`
                : `Exam: ${report.exam.scored_points}/${report.exam.possible_points} · ${report.exam.label_en}`}
            </p>
          )}

          {report.suggestions.length === 0 ? (
            <p className="text-xs text-on-surface-variant" data-testid={`${prefix}-suggestions-empty`}>
              {lang === 'zh'
                ? '本次无超阈值的测量 — 规则引擎不生成任何建议(沉默即诚实)。'
                : 'No above-threshold measurements this session — the rules engine produces no suggestions (silence is honest).'}
            </p>
          ) : (
            <ul data-testid={`${prefix}-suggestions`} className="space-y-1">
              {report.suggestions.map((s, i) => {
                const ev = s.evidence[0]
                return (
                  <li key={`${s.dimension}-${i}`} className="vs-hairline-row flex-wrap gap-x-3 gap-y-0.5 text-xs">
                    <span className="font-medium text-on-surface">
                      {lang === 'zh' ? s.message_zh : s.message_en}
                    </span>
                    <span className="tabular-metrics text-[11px] text-on-surface-variant">
                      {lang === 'zh' ? '证据' : 'evidence'}: {evidenceLine(ev.module, ev.metric, ev.value, ev.segment_id, ev.timestamp, lang)}
                    </span>
                  </li>
                )
              })}
            </ul>
          )}

          {report.error_segments.length > 0 && (
            <div data-testid={`${prefix}-error-segments`}>
              <p className="text-[11px] text-silver-meta">
                {lang === 'zh' ? '错误片段定位(映射回乐谱位置):' : 'Error segments (mapped to score positions):'}
              </p>
              <ul className="py-0.5">
                {report.error_segments.map((e, i) => (
                  <li key={`${e.measurement_id}-${i}`} className="tabular-metrics flex flex-wrap gap-x-3 text-[11px] text-on-surface-variant">
                    <span className="text-error">{e.value}</span>
                    <span>{lang === 'zh' ? '阈值' : 'thr'} {e.threshold}</span>
                    <span>{e.segment_id ?? (lang === 'zh' ? '无片段' : 'no segment')}</span>
                    {e.start_measure != null && (
                      <span>{lang === 'zh' ? `小节 ${e.start_measure}` : `m. ${e.start_measure}`}
                        {e.end_measure != null ? `-${e.end_measure}` : ''}</span>
                    )}
                    <span>{e.measurement_id}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <p className="text-[11px] text-silver-meta">
            {lang === 'zh'
              ? '报告存于后端进程内存(重启即失); 每条建议均由规则引擎基于真实测量生成, 无 LLM 参与评价。'
              : 'Reports live in backend process memory (lost on restart); every suggestion is generated by the rules engine from real measurements — no LLM judgement involved.'}
          </p>
        </div>
      )}
    </div>
  )
}
