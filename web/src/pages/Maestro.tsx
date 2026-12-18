import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { CommandPalette, type CommandItem } from '../components/shell/CommandPalette'
import { getConfiguredApiBase, requestBackendMaestro } from '../data/api'
import type { Analysis } from '../data/types'
import { useI18n } from '../i18n'
import { useStudio, type PracticeEvidenceSnapshot } from '../lib/studioStore'

// ---------------------------------------------------------------------------
// Maestro Studio(V1.0 工作流 L): 教学会话工作台。
// 数据来源全部真实: 录音分析(pitch_curve 实测 F0 序列)与当前乐谱
// (MusicIR 音符事件); 后端为确定性工具编排(POST /api/v1/maestro/feedback,
// source="rules_engine")。GPU 未接入时横幅如实标注"规则式反馈", 绝不伪称
// 模型模式; Qwen 就绪判定来自后端 capability(providers/status)而非前端猜测。
// ---------------------------------------------------------------------------

/** 编排请求的实测数据(与 backend MaestroFeedbackRequest.practice_data 对齐)。 */
interface MaestroPracticePayload {
  pitch_series?: Array<{ note_id: string; ref_hz: number; f0_hz: number[]; times: number[] }>
  score_notes?: Array<{ midi: number; onset_beats: number; dur_beats: number }>
}

/** 单音符表现力证据(与 expression_analyze 工具输出的标量结论对齐)。 */
interface MaestroEvidenceNote {
  index: number
  note_id: string
  ref_hz: number
  status: 'ok' | 'error'
  error?: string
  pitch_center_cents?: number | null
  cents_rms?: number | null
  vibrato_detected?: boolean
  vibrato_rate_hz?: number | null
  vibrato_extent_cents?: number | null
  glide_detected?: boolean
  glide_direction?: string | null
  glide_net_cents?: number | null
}

interface MaestroArrangeEvidence {
  status: string
  reason?: string
  target?: string
  method?: string
  n_notes?: number
  n_unplayable?: number
  transposed_count?: number
  fidelity?: { pitch_ratio: number; rhythm_ratio: number }
}

interface MaestroAcousticsEvidence {
  status: string
  reason?: string
  acoustics?: {
    snr_db?: number | null
    tuning?: { deviation_cents?: number | null; ref_hz?: number | null }
  }
}

interface MaestroFeedbackItem {
  dimension: string
  severity: 'good' | 'info' | 'warning'
  message_en: string
  message_zh: string
}

interface MaestroPlanItem {
  id: string
  dimension: string
  title_en: string
  title_zh: string
  minutes: number
  tempo_bpm: number | null
  reason_en: string
  reason_zh: string
}

/** /maestro/feedback(编排模式)响应子集 — 前端只消费这些字段。 */
interface MaestroStudioResponse {
  source: string
  evidence: {
    tools: {
      expression_analyze?: { status: string; reason?: string; notes?: MaestroEvidenceNote[] }
      arrange?: MaestroArrangeEvidence
      acoustics_ingest?: MaestroAcousticsEvidence
    }
  }
  feedback: MaestroFeedbackItem[]
  plan: MaestroPlanItem[]
  tools_called: Array<{ tool: string; status: string; reason: string }>
  session_id?: string
  turn_index?: number
  qwen_available?: boolean
}

/** 提交编排请求; 后端未配置/网络失败/非 200 返回 null(诚实缺省)。 */
async function postMaestroFeedback(
  payload: Record<string, unknown>,
  apiBase: string,
): Promise<{ ok: true; body: MaestroStudioResponse } | { ok: false; error: string }> {
  try {
    const res = await fetch(`${apiBase}/api/v1/maestro/feedback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (!res.ok) return { ok: false, error: `HTTP ${res.status}` }
    return { ok: true, body: (await res.json()) as MaestroStudioResponse }
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : String(err) }
  }
}

/** 从一条真实录音分析提取单音 F0 序列(仅非空 f0 帧; 上限 20 万帧)。 */
function seriesFromAnalysis(a: Analysis): MaestroPracticePayload['pitch_series'] | null {
  const voiced = a.pitch_curve.filter((p) => p.f0 !== null && p.time !== null)
  if (voiced.length < 2) return null
  const capped = voiced.slice(0, 200000)
  return [
    {
      note_id: a.title,
      ref_hz: a.target_frequency_hz,
      f0_hz: capped.map((p) => p.f0 as number),
      times: capped.map((p) => p.time),
    },
  ]
}

interface ChatTurn {
  id: string
  role: 'user' | 'assistant'
  text: string
  provider?: string
  timestamp: string
}

function buildLocalGroundedReply(
  question: string,
  ev: PracticeEvidenceSnapshot | null,
  lang: 'en' | 'zh',
): string {
  const q = question.toLowerCase()
  if (ev) {
    const cents = ev.mean_cents_error
    const absCents = cents !== null ? Math.abs(cents) : null
    const dirEn = cents === null ? 'unmeasured' : cents > 0 ? 'sharp' : 'flat'
    const dirZh = cents === null ? '未测得' : cents > 0 ? '偏高' : '偏低'
    const vibTextEn =
      ev.vibrato_rate_hz && ev.vibrato_extent_cents
        ? `Measured vibrato: ${ev.vibrato_rate_hz} Hz (±${ev.vibrato_extent_cents} cents).`
        : 'No sustained periodic vibrato detected in this take.'
    const vibTextZh =
      ev.vibrato_rate_hz && ev.vibrato_extent_cents
        ? `检测到揉弦：${ev.vibrato_rate_hz} Hz（幅度 ±${ev.vibrato_extent_cents} 音分）。`
        : '本次录音未检测到持续周期性揉弦。'

    if (lang === 'zh') {
      const drill =
        absCents === null
          ? '请先检查麦克风拾音距离，确保单乐器主音清晰。'
          : absCents <= 8
            ? '音准中心已控制在 ±8 音分以内。下一步建议结合节拍器做 60→84 BPM 渐速连弓换把练习，并保持音头松弛。'
            : absCents <= 18
              ? `当前相对目标音 ${ev.target_note} 略微${dirZh}（${cents! > 0 ? '+' : ''}${cents!.toFixed(1)} 音分）。建议开启 ${ev.target_note} 或邻近空弦持续音，用 4 拍慢长弓听辨拍频消除后再加速。`
              : `当前偏差较大（${cents! > 0 ? '+' : ''}${cents!.toFixed(1)} 音分，${dirZh}）。请先重新核对 A4 基准定弦与左手第 1 指框架，放慢至 60 BPM 分弓逐音校对。`

      return `【本地声学证据处方 · ${ev.source_label}】\n• 目标音：${ev.target_note} | 平均偏差：${cents !== null ? `${cents > 0 ? '+' : ''}${cents.toFixed(1)} 音分` : '—'} | 有效发声占比：${ev.voiced_ratio !== null ? `${Math.round(ev.voiced_ratio * 100)}%` : '—'}\n• ${vibTextZh}\n• 针对性练习建议：${drill}`
    }

    const drillEn =
      absCents === null
        ? 'Check mic proximity and isolate a clear single-instrument phrase.'
        : absCents <= 8
          ? 'Pitch center is locked within ±8 cents. Progress to slurred shifts from 60→84 BPM while preserving bow contact point.'
          : absCents <= 18
            ? `Pitch sits slightly ${dirEn} (${cents! > 0 ? '+' : ''}${cents!.toFixed(1)} cents) against ${ev.target_note}. Play 4-beat slow bows against an open-string drone until beating disappears.`
            : `Intonation drifts noticeably ${dirEn} (${cents! > 0 ? '+' : ''}${cents!.toFixed(1)} cents). Verify open-string tuning and anchor the 1st-finger hand frame with detached slow bows at 60 BPM.`

    return `[Local Evidence-Grounded Plan · ${ev.source_label}]\n• Target: ${ev.target_note} | Mean Error: ${cents !== null ? `${cents > 0 ? '+' : ''}${cents.toFixed(1)} c` : '—'} | Voiced: ${ev.voiced_ratio !== null ? `${Math.round(ev.voiced_ratio * 100)}%` : '—'}\n• ${vibTextEn}\n• Actionable Drill: ${drillEn}`
  }

  // No acoustic evidence loaded yet — answer theory / exam / practice workflow honestly
  if (q.includes('abrsm') || q.includes('exam') || q.includes('考级')) {
    return lang === 'zh'
      ? '【考级备考建议（尚未关联实测录音）】ABRSM 总分为 150 分（3 首乐曲各 30 + 音阶琶音 21 + 视奏 21 + 听力 18）。建议先在「练琴」录制一条音阶，再前往「考级」使用精确 150 分自测表评估薄弱项。'
      : '[Exam Guidance — No Acoustic Take Attached] ABRSM totals 150 marks (30+30+30+21+21+18). Record a scale in Practice first so we can ground your intonation and scales feedback.'
  }
  return lang === 'zh'
    ? '当前尚未关联实测声学证据，因此我不会编造你的音准或揉弦数值。请先前往「练琴」录制一段真实音频、或在「音频分析」上传本地 WAV，随后点击「发送至 AI 证据导师」即可生成精确诊断。你也可以在「模型中心」接入自托管 Qwen2.5-Omni 后端获得开放式多模态问答。'
    : 'No acoustic evidence take is attached yet, so I will not fabricate intonation or vibrato metrics. Record a take in Practice or upload audio in Analysis first — or connect your self-hosted Qwen2.5-Omni backend in Model Hub for open-ended multimodal coaching.'
}

/**
 * 教学会话工作台(V1.0 工作流 L)。
 * 会话: POST/DELETE /api/v1/maestro/session(内存态, 有上限);
 * 导入: 录音分析 pitch_curve(实测 F0)或当前乐谱 MusicIR 事件;
 * 编排: POST /api/v1/maestro/feedback(practice_data)→ 证据表 + 反馈卡 +
 *       练习计划清单, source 恒为 rules_engine(确定性, 无模型文本)。
 * All data real: pitch series from measured pitch_curve, notes from the
 * active MusicIR score; orchestration is deterministic on the backend.
 */
export function MaestroStudioSection() {
  const { lang } = useI18n()
  const { activeScore, latestEvidence, localAnalyses, backendModels } = useStudio()

  const [sessionId, setSessionId] = useState<string | null>(null)
  const [practice, setPractice] = useState<MaestroPracticePayload>({})
  const [dataLabel, setDataLabel] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<MaestroStudioResponse | null>(null)
  const [planDone, setPlanDone] = useState<string[]>([])
  const [analysisId, setAnalysisId] = useState<string>('')

  const apiBase = getConfiguredApiBase()
  // Qwen 就绪判定以后端能力为准(providers 状态或上次编排响应), 绝不前端猜测
  // Qwen readiness comes from backend capability, never a frontend guess.
  const qwenReady =
    result?.qwen_available ??
    (backendModels?.providers?.find((p) => p.id === 'qwen2.5-omni-7b-awq')?.status
      === 'ready')
  const hasData = Boolean(practice.pitch_series?.length || practice.score_notes?.length)

  async function importAnalysis(): Promise<void> {
    setError(null)
    const a = localAnalyses.find((x) => x.sample_id === analysisId)
    if (!a) {
      setError(lang === 'zh' ? '请先选择一条录音分析。' : 'Select a recording analysis first.')
      return
    }
    const series = seriesFromAnalysis(a)
    if (!series) {
      setError(
        lang === 'zh'
          ? '该分析的有效 F0 帧不足(<2), 无法构建音高序列。'
          : 'This analysis has fewer than 2 voiced frames — no usable pitch series.',
      )
      return
    }
    setPractice((prev) => ({ ...prev, pitch_series: series }))
    setDataLabel((prev) => [
      ...prev.filter((l) => !l.startsWith(lang === 'zh' ? '音高序列' : 'Pitch series')),
      `${lang === 'zh' ? '音高序列' : 'Pitch series'}: ${a.title}`,
    ])
  }

  function importScore(): void {
    setError(null)
    const notes = activeScore.parts
      .flatMap((p) => p.events)
      .filter((e) => e.kind === 'note' && e.midi !== null)
      .map((e) => ({
        midi: e.midi as number,
        onset_beats: e.onset_beats,
        dur_beats: e.duration_beats,
      }))
      .slice(0, 500)
    if (notes.length === 0) {
      setError(
        lang === 'zh'
          ? '当前乐谱没有可导入的音符事件。'
          : 'The active score has no note events to import.',
      )
      return
    }
    setPractice((prev) => ({ ...prev, score_notes: notes }))
    setDataLabel((prev) => [
      ...prev.filter((l) => !l.startsWith(lang === 'zh' ? '乐谱音符' : 'Score notes')),
      `${lang === 'zh' ? '乐谱音符' : 'Score notes'}: ${activeScore.title} (${notes.length})`,
    ])
  }

  async function createSession(): Promise<void> {
    setError(null)
    if (!apiBase) {
      setError(lang === 'zh' ? '需要自托管后端。' : 'A self-hosted backend is required.')
      return
    }
    try {
      const res = await fetch(`${apiBase}/api/v1/maestro/session`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label: 'maestro-studio' }),
      })
      if (!res.ok) {
        setError(lang === 'zh' ? `创建会话失败(HTTP ${res.status})` : `Session create failed (HTTP ${res.status})`)
        return
      }
      const body = (await res.json()) as { session_id: string }
      setSessionId(body.session_id)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  async function closeSession(): Promise<void> {
    if (!sessionId || !apiBase) return
    try {
      await fetch(`${apiBase}/api/v1/maestro/session/${sessionId}`, { method: 'DELETE' })
    } finally {
      setSessionId(null)
    }
  }

  async function runFeedback(): Promise<void> {
    if (!apiBase || !hasData || busy) return
    setBusy(true)
    setError(null)
    const payload: Record<string, unknown> = { practice_data: practice }
    if (sessionId) payload.session_id = sessionId
    if (latestEvidence) payload.instrument = latestEvidence.instrument
    const out = await postMaestroFeedback(payload, apiBase)
    if (out.ok) {
      setResult(out.body)
      setPlanDone([])
    } else {
      setError(
        lang === 'zh'
          ? `反馈编排失败: ${out.error}`
          : `Feedback orchestration failed: ${out.error}`,
      )
    }
    setBusy(false)
  }

  function togglePlan(id: string): void {
    setPlanDone((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }

  const expNotes = result?.evidence.tools.expression_analyze?.notes ?? []
  const arrange = result?.evidence.tools.arrange
  const acoustics = result?.evidence.tools.acoustics_ingest
  // 语义色只打在 ≤14pt 的维度标签上; 数值本身不染色(DESIGN.md §2.5)
  const severityClass = (severity: string): string =>
    severity === 'good' ? 'text-primary' : severity === 'warning' ? 'text-error' : 'text-silver-meta'

  return (
    <section className="vs-panel space-y-4" data-testid="maestro-studio">
      {/* 模式横幅: 如实标注当前反馈模式(青=模型已接入 / 金=规则式) / Honest mode banner */}
      <div
        className={`flex items-center gap-2 px-3 py-2 text-xs ${
          qwenReady ? 'bg-primary/15 text-primary' : 'bg-champagne/10 text-champagne-strong'
        }`}
        data-testid="maestro-mode-banner"
      >
        <span className={`vs-status-dot ${qwenReady ? '' : 'vs-status-dot-champagne'}`} />
        <Icon name={qwenReady ? 'auto_awesome' : 'rule'} className="text-[16px]" />
        {qwenReady
          ? lang === 'zh'
            ? '模型模式(Qwen Omni 已接入)'
            : 'Model mode (Qwen Omni connected)'
          : lang === 'zh'
            ? '规则式反馈(GPU 未接入) — 确定性工具编排, 数值全部来自真实测量'
            : 'Rules-based feedback (GPU not connected) — deterministic tool orchestration, all numbers measured'}
      </div>

      <div className="grid grid-cols-1 gap-1 border-t border-outline-variant/30 lg:grid-cols-3 lg:divide-x lg:divide-outline-variant/30">
        {/* 会话 / Session */}
        <div className="space-y-2 p-4">
          <h3 className="vs-readout-label">
            {lang === 'zh' ? '教学会话' : 'Teaching Session'}
          </h3>
          <div className="text-xs text-silver-meta">
            {lang === 'zh' ? '会话 ID' : 'Session ID'}:{' '}
            <span className="tabular-metrics font-semibold text-primary" data-testid="maestro-session-id">
              {sessionId ?? '—'}
            </span>
          </div>
          <div className="flex gap-2">
            {!sessionId ? (
              <button
                type="button"
                onClick={() => void createSession()}
                className="btn-primary px-3 py-1.5 text-xs"
                data-testid="maestro-session-create"
              >
                {lang === 'zh' ? '创建会话' : 'Create Session'}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void closeSession()}
                className="btn-secondary px-3 py-1.5 text-xs"
                data-testid="maestro-session-close"
              >
                {lang === 'zh' ? '关闭会话' : 'Close Session'}
              </button>
            )}
            {result?.turn_index !== undefined && (
              <span className="self-center text-xs text-silver-meta" data-testid="maestro-turn-index">
                {lang === 'zh' ? `第 ${result.turn_index} 轮` : `Turn ${result.turn_index}`}
              </span>
            )}
          </div>
        </div>

        {/* 数据导入 / Import */}
        <div className="space-y-2 p-4">
          <h3 className="vs-readout-label">
            {lang === 'zh' ? '录音分析导入' : 'Import Recording Analysis'}
          </h3>
          {localAnalyses.length === 0 ? (
            <p className="text-xs text-silver-meta">
              {lang === 'zh'
                ? '暂无本地录音分析 — 先在「练琴」或「音频分析」生成。'
                : 'No local analyses yet — record in Practice or analyze in Analysis first.'}
            </p>
          ) : (
            <div className="flex gap-2">
              <select
                value={analysisId}
                onChange={(e) => setAnalysisId(e.target.value)}
                className="studio-input flex-1 rounded-lg px-2 py-1.5 text-xs"
                data-testid="maestro-analysis-select"
              >
                <option value="">{lang === 'zh' ? '选择分析…' : 'Select analysis…'}</option>
                {localAnalyses.map((a) => (
                  <option key={a.sample_id} value={a.sample_id}>
                    {a.title}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => void importAnalysis()}
                className="btn-secondary px-3 py-1.5 text-xs"
                data-testid="maestro-import-analysis"
              >
                {lang === 'zh' ? '载入' : 'Load'}
              </button>
            </div>
          )}
          <button
            type="button"
            onClick={importScore}
            className="btn-secondary w-full px-3 py-1.5 text-xs"
            data-testid="maestro-import-score"
          >
            {lang === 'zh' ? `导入当前乐谱音符(${activeScore.title})` : `Import Active Score Notes (${activeScore.title})`}
          </button>
          <p className="text-xs text-silver-meta" data-testid="maestro-data-summary">
            {dataLabel.length > 0
              ? dataLabel.join(' | ')
              : lang === 'zh'
                ? '未导入数据(不预填任何虚假测量)。'
                : 'No data imported (zero pre-filled metrics).'}
          </p>
        </div>

        {/* 运行 / Run */}
        <div className="space-y-2 p-4">
          <h3 className="vs-readout-label">
            {lang === 'zh' ? '生成反馈' : 'Generate Feedback'}
          </h3>
          <p className="text-xs text-silver-meta">
            {lang === 'zh'
              ? '后端白名单工具: expression/analyze(揉弦/音准) + arrange(编配) + audiotools 证据摄取。'
              : 'Backend whitelisted tools: expression/analyze (vibrato/intonation) + arrange + audiotools evidence ingest.'}
          </p>
          <button
            type="button"
            onClick={() => void runFeedback()}
            disabled={busy || !hasData || !apiBase}
            className="btn-primary w-full px-3 py-2 text-xs disabled:opacity-45"
            data-testid="maestro-run-feedback"
          >
            {busy
              ? lang === 'zh'
                ? '编排中…'
                : 'Orchestrating…'
              : lang === 'zh'
                ? '运行工具编排'
                : 'Run Tool Orchestration'}
          </button>
        </div>
      </div>

      {error && (
        <p className="text-xs text-error" data-testid="maestro-studio-error">
          {error}
        </p>
      )}

      {result && (
        <div className="space-y-4">
          {/* 证据表 / Evidence table */}
          {expNotes.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs" data-testid="maestro-evidence-table">
                <thead className="text-silver-meta">
                  <tr>
                    <th className="py-1.5 pr-3">{lang === 'zh' ? '音符' : 'Note'}</th>
                    <th className="py-1.5 pr-3">{lang === 'zh' ? '参考 Hz' : 'Ref Hz'}</th>
                    <th className="py-1.5 pr-3">{lang === 'zh' ? '中心(音分)' : 'Center (cents)'}</th>
                    <th className="py-1.5 pr-3">{lang === 'zh' ? '揉弦 Hz' : 'Vibrato Hz'}</th>
                    <th className="py-1.5 pr-3">{lang === 'zh' ? '幅度(音分)' : 'Extent (c)'}</th>
                    <th className="py-1.5">{lang === 'zh' ? '滑音' : 'Glide'}</th>
                  </tr>
                </thead>
                <tbody>
                  {expNotes.slice(0, 16).map((n) => (
                    <tr key={`${n.index}-${n.note_id}`} className="border-t border-outline-variant/40" data-testid="maestro-evidence-row">
                      <td className="py-1.5 pr-3 font-medium text-on-surface">{n.note_id}</td>
                      <td className="tabular-metrics py-1.5 pr-3 text-silver-meta">{n.ref_hz}</td>
                      {n.status === 'error' ? (
                        <td colSpan={4} className="py-1.5 text-error">
                          {n.error ?? 'error'}
                        </td>
                      ) : (
                        <>
                          <td className="tabular-metrics py-1.5 pr-3 text-primary">
                            {n.pitch_center_cents !== null && n.pitch_center_cents !== undefined
                              ? `${n.pitch_center_cents > 0 ? '+' : ''}${n.pitch_center_cents.toFixed(1)}`
                              : '—'}
                          </td>
                          <td className="tabular-metrics py-1.5 pr-3 text-on-surface">
                            {n.vibrato_detected && n.vibrato_rate_hz ? n.vibrato_rate_hz.toFixed(1) : '—'}
                          </td>
                          <td className="tabular-metrics py-1.5 pr-3 text-on-surface">
                            {n.vibrato_detected && n.vibrato_extent_cents ? n.vibrato_extent_cents.toFixed(0) : '—'}
                          </td>
                          <td className="py-1.5 text-on-surface">
                            {n.glide_detected ? `${n.glide_direction ?? ''} ${Math.abs(n.glide_net_cents ?? 0).toFixed(0)}c` : '—'}
                          </td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
              {expNotes.length > 16 && (
                <p className="mt-1 text-[10px] text-silver-meta">
                  {lang === 'zh' ? `仅显示前 16 / 共 ${expNotes.length} 个音符` : `First 16 of ${expNotes.length} notes`}
                </p>
              )}
            </div>
          )}

          {/* 编配/声学摘要 / Arrangement & acoustics summaries — 规格行 */}
          {arrange?.status === 'ok' && (
            <div className="vs-well p-3 text-xs text-on-surface" data-testid="maestro-arrange-summary">
              {lang === 'zh' ? '编配建议' : 'Arrangement'}: {arrange.target} / {arrange.method} —{' '}
              {arrange.n_notes} {lang === 'zh' ? '音符' : 'notes'}, {arrange.n_unplayable}{' '}
              {lang === 'zh' ? '不可演奏' : 'unplayable'}, {arrange.transposed_count}{' '}
              {lang === 'zh' ? '移调' : 'transposed'},{' '}
              {lang === 'zh' ? '音高保真' : 'pitch fidelity'} {arrange.fidelity?.pitch_ratio}
            </div>
          )}
          {acoustics?.status === 'ok' && acoustics.acoustics && (
            <div className="vs-well p-3 text-xs text-on-surface" data-testid="maestro-acoustics-summary">
              {lang === 'zh' ? '声学证据' : 'Acoustics'}:{' '}
              {acoustics.acoustics.tuning?.deviation_cents !== null &&
              acoustics.acoustics.tuning?.deviation_cents !== undefined
                ? `${lang === 'zh' ? '调音偏差' : 'tuning'} ${acoustics.acoustics.tuning.deviation_cents.toFixed(1)}c · `
                : ''}
              {acoustics.acoustics.snr_db != null
                ? `SNR ${acoustics.acoustics.snr_db.toFixed(1)} dB`
                : lang === 'zh'
                  ? 'SNR 不可测'
                  : 'SNR unmeasurable'}
            </div>
          )}

          {/* 反馈卡 / Feedback cards */}
          <div className="space-y-2" data-testid="maestro-feedback-list">
            {result.feedback.map((f, i) => (
              <div key={`${f.dimension}-${i}`} className="vs-well p-3" data-testid="maestro-feedback-card">
                <div className="flex items-center justify-between">
                  <span className={`text-xs font-semibold uppercase ${severityClass(f.severity)}`}>
                    {f.dimension}
                  </span>
                  <span className="text-[10px] text-silver-meta">{result.source}</span>
                </div>
                <p className="mt-1.5 whitespace-pre-line text-xs leading-relaxed text-on-surface">
                  {lang === 'zh' ? f.message_zh : f.message_en}
                </p>
              </div>
            ))}
          </div>

          {/* 练习计划清单 / Practice plan checklist */}
          {result.plan.length > 0 && (
            <div className="space-y-1.5" data-testid="maestro-plan-list">
              <h3 className="text-sm font-semibold text-on-surface">
                {lang === 'zh' ? '练习计划' : 'Practice Plan'}
              </h3>
              {result.plan.map((p) => (
                <label
                  key={p.id}
                  className="vs-well flex cursor-pointer items-start gap-2 p-3 text-xs"
                  data-testid="maestro-plan-item"
                >
                  <input
                    type="checkbox"
                    checked={planDone.includes(p.id)}
                    onChange={() => togglePlan(p.id)}
                    className="mt-0.5"
                  />
                  <span>
                    <span className="font-semibold text-on-surface">
                      {lang === 'zh' ? p.title_zh : p.title_en}
                    </span>
                    <span className="text-silver-meta">
                      {' '}
                      · {p.minutes} min{p.tempo_bpm ? ` · ${p.tempo_bpm} BPM` : ''}
                    </span>
                    <br />
                    <span className="text-silver-meta">{lang === 'zh' ? p.reason_zh : p.reason_en}</span>
                  </span>
                </label>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  )
}

export function Maestro() {
  const { lang } = useI18n()
  const { latestEvidence, setLatestEvidence, practiceRecords, backendHealth } = useStudio()

  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const chatInputRef = useRef<HTMLInputElement | null>(null)

  const quickPrompts =
    lang === 'zh'
      ? [
          '根据我最近的实测数据，制定 15 分钟针对性练琴计划',
          '我的揉弦和音准中心应该先练哪一项？',
          'ABRSM 考级音阶与视奏怎么高效备考？',
          '如何把小提琴旋律改编成吉他指板谱？',
        ]
      : [
          'Build a 15-minute targeted practice plan from my latest take',
          'Should I prioritize pitch center or vibrato stability first?',
          'How should I structure ABRSM scales and sight-reading prep?',
          'How do I arrange a violin melody cleanly for guitar TAB?',
        ]

  async function handleSend(textOverride?: string) {
    const msg = (textOverride ?? input).trim()
    if (!msg || sending) return
    setInput('')
    const userTurn: ChatTurn = {
      id: `u_${Date.now()}`,
      role: 'user',
      text: msg,
      timestamp: new Date().toLocaleTimeString(),
    }
    setTurns((prev) => [...prev, userTurn])
    setSending(true)

    try {
      if (backendHealth) {
        const res = await requestBackendMaestro({
          question: msg,
          instrument: latestEvidence?.instrument ?? 'violin',
          language: lang,
          preferred_provider: 'auto',
          evidence: latestEvidence
            ? {
                instrument: latestEvidence.instrument,
                target_note: latestEvidence.target_note,
                mean_cents_error: latestEvidence.mean_cents_error,
                std_cents_error: latestEvidence.std_cents_error,
                voiced_ratio: latestEvidence.voiced_ratio,
                vibrato_rate_hz: latestEvidence.vibrato_rate_hz,
                vibrato_extent_cents: latestEvidence.vibrato_extent_cents,
                source_label: latestEvidence.source_label,
              }
            : {},
        })
        if (res) {
          setTurns((prev) => [
            ...prev,
            {
              id: `a_${Date.now()}`,
              role: 'assistant',
              text: lang === 'zh' ? res.reply.zh : res.reply.en,
              provider: res.provider_used,
              timestamp: new Date().toLocaleTimeString(),
            },
          ])
        } else {
          const localReply = buildLocalGroundedReply(msg, latestEvidence, lang)
          setTurns((prev) => [
            ...prev,
            {
              id: `a_${Date.now()}`,
              role: 'assistant',
              text: localReply,
              provider: 'browser_local_grounded_coach',
              timestamp: new Date().toLocaleTimeString(),
            },
          ])
        }
      } else {
        const localReply = buildLocalGroundedReply(msg, latestEvidence, lang)
        setTurns((prev) => [
          ...prev,
          {
            id: `a_${Date.now()}`,
            role: 'assistant',
            text: localReply,
            provider: 'browser_local_grounded_coach',
            timestamp: new Date().toLocaleTimeString(),
          },
        ])
      }
    } catch {
      const fallback = buildLocalGroundedReply(msg, latestEvidence, lang)
      setTurns((prev) => [
        ...prev,
        {
          id: `a_${Date.now()}`,
          role: 'assistant',
          text: fallback,
          provider: 'browser_local_fallback',
          timestamp: new Date().toLocaleTimeString(),
        },
      ])
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="vs-eyebrow mb-1 block">
            {lang === 'zh' ? '工作站 · WORKSTATION' : 'WORKSTATION'}
          </span>
          <h1 className="text-[17px] font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? 'AI 声学证据音乐导师' : 'AI Evidence-Grounded Music Maestro'}
          </h1>
          <p className="mt-1 text-xs text-on-surface-variant">
            {lang === 'zh'
              ? '严格依据真实声学测量或你的练琴历史给出处方，不编造未测数据；连接自托管 Qwen2.5-Omni 后自动升级为多模态深度对话'
              : 'Strictly grounded in your measured acoustic evidence — zero fabricated metrics. Automatically upgrades to self-hosted Qwen2.5-Omni when connected'}
          </p>
        </div>
        <CapabilityTag status={backendHealth ? 'tested' : 'implemented'} />
      </header>

      {/* 教学会话工作台(V1.0 工作流 L): 会话/导入/编排反馈/练习计划 */}
      <MaestroStudioSection />
      <OmniPanel />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left Evidence Panel */}
        <aside className="space-y-2.5 lg:col-span-4">
          <div className="vs-panel">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh' ? '当前绑定声学证据' : 'Attached Acoustic Evidence'}
              </span>
              {latestEvidence && (
                <button
                  type="button"
                  onClick={() => setLatestEvidence(null)}
                  className="text-[11px] text-silver-meta hover:text-error"
                >
                  {lang === 'zh' ? '解绑' : 'Detach'}
                </button>
              )}
            </div>

            {!latestEvidence ? (
              <div className="vs-well m-3 p-4 text-xs text-silver-meta">
                <p>
                  {lang === 'zh'
                    ? '当前尚未加载任何实测录音数据（为保证科学真实，系统启动时不预填虚假测试结果）。'
                    : 'No real performance take attached yet (zero fake metrics pre-loaded).'}
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Link to="/practice" className="btn-primary py-1.5 text-xs">
                    {lang === 'zh' ? '去录制实测' : 'Record Take'}
                  </Link>
                  <Link to="/gallery" className="btn-secondary py-1.5 text-xs">
                    {lang === 'zh' ? '选参考样本' : 'Load Sample'}
                  </Link>
                </div>
              </div>
            ) : (
              <div className="vs-well m-3 space-y-2 p-3.5 text-xs">
                <div className="font-semibold text-on-surface">{latestEvidence.source_label}</div>
                <div className="grid grid-cols-2 gap-2 pt-1">
                  <div>
                    <div className="text-[10px] text-silver-meta">{lang === 'zh' ? '目标音' : 'Target'}</div>
                    <div className="tabular-metrics font-semibold text-primary">{latestEvidence.target_note}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-silver-meta">{lang === 'zh' ? '平均偏差' : 'Mean Error'}</div>
                    <div className="tabular-metrics font-semibold text-primary">
                      {latestEvidence.mean_cents_error !== null
                        ? `${latestEvidence.mean_cents_error > 0 ? '+' : ''}${latestEvidence.mean_cents_error.toFixed(1)} c`
                        : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-silver-meta">{lang === 'zh' ? '发声占比' : 'Voiced'}</div>
                    <div className="tabular-metrics font-semibold text-on-surface">
                      {latestEvidence.voiced_ratio !== null
                        ? `${Math.round(latestEvidence.voiced_ratio * 100)}%`
                        : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-silver-meta">{lang === 'zh' ? '揉弦' : 'Vibrato'}</div>
                    <div className="tabular-metrics font-semibold text-on-surface">
                      {latestEvidence.vibrato_rate_hz ? `${latestEvidence.vibrato_rate_hz} Hz` : '—'}
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Real Practice History Switcher */}
          <div className="vs-panel">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh' ? '从本地历史记录切换证据' : 'Attach from Practice History'}
              </span>
            </div>
            <div className="p-4 text-xs">
            {practiceRecords.length === 0 ? (
              <p className="text-silver-meta">
                {lang === 'zh' ? '暂无已保存的练琴历史记录。' : 'No saved practice records yet.'}
              </p>
            ) : (
              <div className="space-y-1.5">
                {practiceRecords.slice(0, 5).map((rec) => (
                  <button
                    key={rec.id}
                    type="button"
                    onClick={() =>
                      setLatestEvidence({
                        instrument: rec.instrument,
                        target_note: rec.targetNote,
                        mean_cents_error: rec.meanCentsError,
                        std_cents_error: null,
                        voiced_ratio: rec.voicedRatio,
                        vibrato_rate_hz: null,
                        vibrato_extent_cents: null,
                        source_label: rec.title,
                        recorded_at: rec.createdAt,
                      })
                    }
                    className="vs-well flex w-full items-center justify-between px-3 py-2 text-left hover:border-primary-container/60"
                  >
                    <span className="truncate font-medium text-on-surface">{rec.title}</span>
                    <span className="tabular-metrics shrink-0 text-primary">{rec.targetNote}</span>
                  </button>
                ))}
              </div>
            )}
            </div>
          </div>
        </aside>

        {/* Right Conversation Workspace */}
        <section className="vs-panel flex min-h-[480px] flex-col lg:col-span-8">
          <div className="vs-panel-head">
            <span>
              {backendHealth
                ? lang === 'zh'
                  ? '推理引擎：自托管后端 ModelGateway (Qwen2.5-Omni / BYOK)'
                  : 'Engine: Self-Hosted ModelGateway (Qwen2.5-Omni / BYOK)'
                : lang === 'zh'
                  ? '推理引擎：浏览器本地声学规则导师（未连接远程大模型）'
                  : 'Engine: Browser Local Grounded Coach (No remote LLM connected)'}
            </span>
            {turns.length > 0 && (
              <button
                type="button"
                onClick={() => setTurns([])}
                className="text-xs text-silver-meta hover:text-on-surface"
              >
                {lang === 'zh' ? '清空对话' : 'Clear Chat'}
              </button>
            )}
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto p-4">
            {turns.length === 0 ? (
              <div className="py-8 text-center">
                <Icon name="psychology" className="mx-auto text-[34px] text-primary" />
                <p className="mt-2 text-sm font-medium text-on-surface">
                  {lang === 'zh' ? '随时提问演奏、音准、乐理或考级问题' : 'Ask about intonation, vibrato, theory, or exam prep'}
                </p>
                <div className="mt-4 flex flex-wrap justify-center gap-2">
                  {quickPrompts.map((qp) => (
                    <button
                      key={qp}
                      type="button"
                      onClick={() => void handleSend(qp)}
                      className="rounded-lg border border-outline-variant/60 bg-graphite-surface px-3 py-2 text-xs text-on-surface transition-colors hover:border-primary-container"
                    >
                      {qp}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              turns.map((turn) => (
                <div
                  key={turn.id}
                  className={`flex ${turn.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[85%] whitespace-pre-line rounded-xl px-4 py-3 text-xs leading-relaxed ${
                      turn.role === 'user'
                        ? 'bg-primary-container text-on-primary-fixed'
                        : 'vs-well text-on-surface'
                    }`}
                  >
                    <div>{turn.text}</div>
                    <div className="tabular-metrics mt-1.5 text-[10px] opacity-70">
                      {turn.timestamp}
                      {turn.provider ? ` · ${turn.provider}` : ''}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault()
              void handleSend()
            }}
            className="mt-3 flex gap-2 border-t border-outline-variant/40 p-3"
          >
            <input
              ref={chatInputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              aria-label={lang === 'zh' ? '提问输入框' : 'Question input'}
              placeholder={
                lang === 'zh'
                  ? '输入演奏问题、乐理分析或考级策略…'
                  : 'Ask about technique, intonation, harmony, or exam prep…'
              }
              className="studio-input flex-1 rounded-lg px-3.5 py-2.5 text-xs"
            />
            <button type="submit" disabled={sending || !input.trim()} className="btn-primary px-4 text-xs disabled:opacity-45">
              <Icon name="send" className="text-[16px]" />
              <span>{lang === 'zh' ? '发送' : 'Send'}</span>
            </button>
          </form>
        </section>
      </div>

      <CommandPalette
        commands={[
          ...quickPrompts.map((qp, i) => ({
            id: `quick-${i}`,
            label: qp,
            hint: 'ASK',
            run: () => void handleSend(qp),
          })),
          {
            id: 'clear-chat',
            label: lang === 'zh' ? '清空对话' : 'Clear chat',
            run: () => setTurns([]),
          },
          {
            id: 'focus-input',
            label: lang === 'zh' ? '聚焦提问输入框' : 'Focus question input',
            run: () => chatInputRef.current?.focus(),
          },
        ]}
        kbdHint="Ctrl K"
      />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Omni 音频理解面板(R6.6 P0): 上传演奏音频 + 提问 → Qwen2.5-Omni Thinker。
// 数据链路全部真实: POST /api/v1/omni/analyze 入队 job_type="omni", 常驻
// CPU worker(反量化 BF16 副本)消费; 回答仅来自真实推理输出 — 权重不在位
// 时后端 503, 面板如实提示, 绝不伪造教学文本。Thinker-only(Talker 按
// R6.3 授权暂禁), CPU 推理分钟级 — 界面如实标注, 不承诺实时。
// EN: real Omni audio-understanding loop — upload + question → queue →
// resident CPU worker → real Thinker text. 503 with honest notice when the
// dequantized weights are absent; no fabricated teaching text, ever.
// ---------------------------------------------------------------------------
interface OmniJobView {
  status: string
  answer_url: string | null
  error: string | null
  answer_meta: { chars?: number | null; device?: string | null; model?: string | null } | null
}

const OMNI_POLL_TIMEOUT_MS = 900000

function OmniPanel() {
  const { lang } = useI18n()
  const apiBase = getConfiguredApiBase()
  const [question, setQuestion] = useState(
    lang === 'zh' ? '请分析这段音频的音乐特征(音高、节奏、音色、演奏技法)。' : 'Analyze the musical features of this audio (pitch, rhythm, timbre, technique).')
  const [file, setFile] = useState<File | null>(null)
  const [phase, setPhase] = useState<'idle' | 'uploading' | 'queued' | 'running' | 'done' | 'error'>('idle')
  const [statusText, setStatusText] = useState('')
  const [answer, setAnswer] = useState('')
  const [error, setError] = useState<string | null>(null)

  async function submit() {
    if (!file || phase === 'uploading' || phase === 'queued' || phase === 'running') return
    setPhase('uploading')
    setError(null)
    setAnswer('')
    setStatusText(lang === 'zh' ? '上传音频…' : 'Uploading audio…')
    const fd = new FormData()
    fd.append('audio', file)
    fd.append('question', question)
    try {
      const res = await fetch(`${apiBase}/api/v1/omni/analyze`, { method: 'POST', body: fd })
      if (!res.ok) {
        const body = await res.json().catch(() => null)
        throw new Error(body?.detail?.detail ?? body?.detail ?? `HTTP ${res.status}`)
      }
      const accepted = await res.json()
      setPhase('queued')
      setStatusText(lang === 'zh'
        ? `已入队 ${accepted.job_id.slice(0, 8)}…(CPU 推理分钟级, 如实等待)`
        : `Queued ${accepted.job_id.slice(0, 8)}… (CPU inference takes minutes)`)
      const t0 = Date.now()
      for (;;) {
        if (Date.now() - t0 > OMNI_POLL_TIMEOUT_MS) throw new Error(lang === 'zh' ? '等待超时(15 分钟)' : 'Timed out after 15 minutes')
        await new Promise((r) => setTimeout(r, 3000))
        const jr = await fetch(`${apiBase}/api/v1/omni/jobs/${accepted.job_id}`)
        if (!jr.ok) continue
        const jv: OmniJobView = await jr.json()
        setPhase(jv.status === 'succeeded' ? 'done' : (jv.status === 'failed' || jv.status === 'dead_letter') ? 'error' : jv.status === 'running' ? 'running' : 'queued')
        if (jv.status === 'failed' || jv.status === 'dead_letter') throw new Error(jv.error ?? 'worker reported failure')
        if (jv.status !== 'succeeded') continue
        setStatusText(lang === 'zh' ? '生成完成' : 'Answer ready')
        const ar = await fetch(`${apiBase}${jv.answer_url}`)
        setAnswer(await ar.text())
        return
      }
    } catch (e) {
      setPhase('error')
      setError(String(e))
    }
  }

  const busy = phase === 'uploading' || phase === 'queued' || phase === 'running'
  return (
    <section className="vs-panel space-y-3" data-testid="maestro-omni">
      <div className="flex items-center gap-2">
        <Icon name="school" className="text-primary" />
        <h3 className="text-sm font-semibold text-on-surface">
          {lang === 'zh' ? 'Omni 听奏问答(Qwen2.5-Omni · Thinker · CPU)' : 'Omni Audio Q&A (Qwen2.5-Omni · Thinker · CPU)'}
        </h3>
      </div>
      <p className="text-xs text-silver-meta">
        {lang === 'zh'
          ? '上传一段真实演奏录音并提问; 回答由本地自托管 Omni 模型真实推理生成(CPU 分钟级)。Talker 语音输出暂禁(R6.3 授权), 仅文本。'
          : 'Upload a real performance recording and ask; answers come from the self-hosted Omni model (CPU, minutes-level). Talker voice output is disabled (per R6.3); text only.'}
      </p>
      <input
        type="file"
        accept="audio/*"
        data-testid="maestro-omni-file"
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        className="block w-full text-xs text-on-surface file:mr-3 file:rounded file:border-0 file:bg-primary file:px-3 file:py-1.5 file:text-xs file:text-on-primary"
      />
      <input
        value={question}
        data-testid="maestro-omni-question"
        onChange={(e) => setQuestion(e.target.value)}
        placeholder={lang === 'zh' ? '想问 Omni 什么?' : 'Ask Omni…'}
        className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
      />
      <button
        data-testid="maestro-omni-submit"
        onClick={() => { void submit() }}
        disabled={!file || busy}
        className="btn-primary text-xs"
      >
        {busy ? (lang === 'zh' ? '推理中…' : 'Running…') : (lang === 'zh' ? '提交音频理解' : 'Analyze audio')}
      </button>
      {statusText && (
        <p className="text-xs text-silver-meta" data-testid="maestro-omni-status">{statusText}</p>
      )}
      {error && (
        <p className="text-xs text-error" data-testid="maestro-omni-error">{error}</p>
      )}
      {answer && (
        <div className="vs-well p-3 text-xs whitespace-pre-wrap text-on-surface" data-testid="maestro-omni-answer">
          {answer}
        </div>
      )}
    </section>
  )
}
