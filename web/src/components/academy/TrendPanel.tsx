/**
 * Academy 历史趋势面板 (V1.0 Round 5, Agent AA).
 *
 * EN: Trend of ONE metric across reports the user actually saved via
 *     POST /academy/reports. Empty history renders the honest
 *     "no data yet" state (status=no_data from the backend) — no synthetic
 *     curve is ever drawn. Values are shown as a precise tabular list plus
 *     a first→last delta, so every number stays traceable to its report id.
 *
 * ZH: 单指标历史趋势, 只聚合用户通过 POST /academy/reports 真实保存的
 *     报告。空历史如实渲染"暂无数据"(后端 status=no_data) — 绝不画合成
 *     曲线。数值以精确表格列出并给出首→末差值, 每个数字都可溯源到对应
 *     报告 ID。
 */
import { useEffect, useState } from 'react'
import { AcademyApiError, fetchTrend, type TrendResponse } from './academyClient'

export interface TrendPanelProps {
  lang: 'zh' | 'en'
  metric: string
  module?: 'performance' | 'exam' | 'motion'
  studentId?: string
  /** Bump to re-fetch after saving a report / 保存报告后递增以刷新。 */
  refreshKey?: number
  testIdPrefix?: string
}

export function TrendPanel(props: TrendPanelProps) {
  const { lang, metric, module = 'performance', studentId, refreshKey = 0 } = props
  const prefix = props.testIdPrefix ?? 'academy-trend'
  const [trend, setTrend] = useState<TrendResponse | null>(null)
  const [state, setState] = useState<'loading' | 'error' | 'done'>('loading')
  const [errorMsg, setErrorMsg] = useState('')

  useEffect(() => {
    let alive = true
    setState('loading')
    setErrorMsg('')
    fetchTrend(metric, module, studentId)
      .then((t) => {
        if (!alive) return
        setTrend(t)
        setState('done')
      })
      .catch((e) => {
        if (!alive) return
        setErrorMsg(humanError(e, lang))
        setState('error')
      })
    return () => {
      alive = false
    }
  }, [metric, module, studentId, refreshKey, lang])

  const improving =
    trend?.status === 'ok' && trend.last_value < trend.first_value

  return (
    <div data-testid={`${prefix}-panel`}>
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="text-xs font-medium text-on-surface">
          {lang === 'zh' ? `趋势 · ${metric}` : `Trend · ${metric}`}
        </span>
        <span className="tabular-metrics text-[11px] text-silver-meta">
          {lang === 'zh' ? '(仅真实保存的报告)' : '(saved reports only)'}
        </span>
      </div>

      {state === 'loading' && (
        <p className="mt-1 text-xs text-silver-meta" data-testid={`${prefix}-loading`}>
          {lang === 'zh' ? '加载趋势中…' : 'Loading trend…'}
        </p>
      )}
      {state === 'error' && (
        <p className="mt-1 text-xs text-error" data-testid={`${prefix}-error`}>{errorMsg}</p>
      )}
      {state === 'done' && trend?.status === 'no_data' && (
        <p className="vs-well mt-1 rounded-lg px-3 py-2 text-xs text-on-surface-variant" data-testid={`${prefix}-nodata`}>
          {lang === 'zh' ? trend.message_zh : trend.message_en}
        </p>
      )}
      {state === 'done' && trend?.status === 'ok' && (
        <div className="mt-1 space-y-1" data-testid={`${prefix}-data`}>
          <p className="tabular-metrics text-[11px] text-on-surface-variant">
            {lang === 'zh'
              ? `共 ${trend.n_points} 点 · 首 ${trend.first_value} → 末 ${trend.last_value} · ${
                  improving ? '偏差收窄' : '未见收窄'
                }`
              : `${trend.n_points} point(s) · first ${trend.first_value} → last ${trend.last_value} · ${
                  improving ? 'deviation narrowing' : 'no narrowing yet'
                }`}
          </p>
          <ul className="vs-hairline-row py-0.5" data-testid={`${prefix}-points`}>
            {trend.points.map((p) => (
              <li
                key={`${p.report_id}-${p.timestamp}`}
                className="tabular-metrics flex gap-3 text-[11px] text-silver-meta"
              >
                <span>{new Date(p.timestamp * 1000).toLocaleTimeString()}</span>
                <span className="font-medium text-on-surface-variant">{p.value}</span>
                <span>{p.report_id}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

export function humanError(e: unknown, lang: 'zh' | 'en'): string {
  if (e instanceof AcademyApiError) {
    return lang === 'zh'
      ? `后端错误(${e.status}): ${e.message}`
      : `Backend error (${e.status}): ${e.message}`
  }
  return lang === 'zh' ? `请求失败: ${String(e)}` : `Request failed: ${String(e)}`
}
