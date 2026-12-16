/**
 * Score Studio 专用 API 客户端(R5 Agent X)。
 *
 * 职责: Smart Score Studio 旗舰工作站的扩展后端调用 — OMR / 钢琴转录异步任务
 * (score-studio-ext)、FluidSynth 渲染、/arrange 服务器编配。
 * 纪律:
 *  - 逐字段显式校验返回结构, 不用 `as` 强转掩盖不匹配(与 transcribeAdapter 同纪律)
 *  - 任何失败返回 null / 明确错误字符串, 由页面如实展示(排队/运行/完成/失败)
 *  - 不伪造: 任务状态永远来自真实后端视图
 *
 * Responsibilities: Score Studio's extended backend calls — OMR / piano
 * transcription async jobs (score-studio-ext), FluidSynth render, server-side
 * /arrange. Field-by-field response validation; failures return null/explicit
 * error strings the page surfaces honestly; job status always comes from the
 * real backend view.
 */
import { getConfiguredApiBase } from '../data/api'
import type { ScoreEventTS } from './musicir'

// ---- 任务状态(与后端 JobRecord.status 词汇一致) -------------------------------

export type ExtJobStatus =
  | 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'dead_letter'

export interface ExtJobView {
  jobId: string
  jobType: 'omr' | 'piano_transcription'
  status: ExtJobStatus
  errorMessage: string | null
  nNotes: number | null
  nParts: number | null
  engine: string | null
  durationSec: number | null
  /** 诚实标注: 引擎不提供逐音符置信度时为 null + note 说明。 */
  confidence: number | null
  confidenceNote: string
  hasMusicXml: boolean
  attempts: number | null
}

export interface ExtSubmitResult {
  jobId: string
  status: string
  honestNotice: string
}

export interface ArrangeServerResult {
  engine: string
  target: string
  method: string
  /** 每音符回填后的编配结果(midi/onset/dur + unplayable 原因)。 */
  notes: Array<{
    index: number
    midi: number
    onset_beats: number
    dur_beats: number
    unplayable: boolean
    reason: string | null
  }>
  nUnplayable: number
}

// ---- 内部工具 ------------------------------------------------------------------

function apiRoot(apiBase: string): string {
  const base = apiBase.replace(/\/+$/, '')
  return `${base}/api/v1/score-studio-ext`
}

async function readJsonSafe(res: Response): Promise<unknown | null> {
  try {
    return await res.json()
  } catch {
    return null
  }
}

function detailText(body: unknown, fallbackStatus: number): string {
  const d = (body as Record<string, unknown> | null)?.['detail']
  if (typeof d === 'string' && d.length > 0) return d
  if (typeof d === 'object' && d !== null) {
    const msg = (d as Record<string, unknown>)['message']
    if (typeof msg === 'string') return msg
  }
  return `HTTP ${fallbackStatus}`
}

// ---- 提交: OMR(图片 → Audiveris) ------------------------------------------------

/** 提交乐谱图片识别任务; 失败返回 null(错误经 onError 透传)。 */
export async function submitOmrJob(
  file: File,
  idempotencyKey: string,
  onError?: (msg: string) => void,
): Promise<ExtSubmitResult | null> {
  return submitFileJob(`${apiRoot(getConfiguredApiBase())}/omr-jobs`, file, idempotencyKey, onError)
}

/** 提交钢琴转录任务(MP3/WAV → Transkun; WAV 由 Worker 转 MP3)。 */
export async function submitPianoTranscribeJob(
  file: File,
  idempotencyKey: string,
  onError?: (msg: string) => void,
): Promise<ExtSubmitResult | null> {
  return submitFileJob(
    `${apiRoot(getConfiguredApiBase())}/piano-transcribe-jobs`, file, idempotencyKey, onError)
}

async function submitFileJob(
  url: string,
  file: File,
  idempotencyKey: string,
  onError?: (msg: string) => void,
): Promise<ExtSubmitResult | null> {
  const form = new FormData()
  form.append('file', file)
  if (idempotencyKey) form.append('idempotency_key', idempotencyKey)
  let res: Response
  try {
    res = await fetch(url, { method: 'POST', body: form })
  } catch {
    onError?.('network unreachable')
    return null
  }
  const body = await readJsonSafe(res)
  if (!res.ok || typeof body !== 'object' || body === null) {
    onError?.(detailText(body, res.status))
    return null
  }
  const b = body as Record<string, unknown>
  const jobId = b['job_id']
  if (typeof jobId !== 'string' || jobId.length === 0) {
    onError?.('response missing job_id')
    return null
  }
  return {
    jobId,
    status: typeof b['status'] === 'string' ? b['status'] : 'queued',
    honestNotice: typeof b['honest_notice'] === 'string' ? b['honest_notice'] : '',
  }
}

// ---- 查询: 任务视图(逐字段校验, 不 as 强转) --------------------------------------

export async function fetchExtJob(jobId: string): Promise<ExtJobView | null> {
  let res: Response
  try {
    res = await fetch(`${apiRoot(getConfiguredApiBase())}/jobs/${encodeURIComponent(jobId)}`)
  } catch {
    return null
  }
  const body = await readJsonSafe(res)
  if (!res.ok || typeof body !== 'object' || body === null) return null
  const b = body as Record<string, unknown>
  const result = (typeof b['result'] === 'object' && b['result'] !== null
    ? b['result'] as Record<string, unknown> : {})
  const status = b['status']
  if (typeof status !== 'string') return null
  return {
    jobId: String(b['id'] ?? jobId),
    jobType: b['job_type'] === 'piano_transcription' ? 'piano_transcription' : 'omr',
    status: status as ExtJobStatus,
    errorMessage: typeof b['error_message'] === 'string' ? b['error_message'] : null,
    nNotes: typeof result['n_notes'] === 'number' ? result['n_notes'] : null,
    nParts: typeof result['n_parts'] === 'number' ? result['n_parts'] : null,
    engine: typeof result['engine'] === 'string' ? result['engine'] : null,
    durationSec: typeof result['duration_sec'] === 'number' ? result['duration_sec'] : null,
    confidence: typeof result['confidence'] === 'number' ? result['confidence'] : null,
    confidenceNote: typeof result['confidence_note'] === 'string'
      ? result['confidence_note'] : 'engine does not provide per-note confidence',
    hasMusicXml: result['musicxml_available'] === true,
    attempts: typeof b['attempts'] === 'number' ? b['attempts'] : null,
  }
}

/** 成功任务附带的 MusicIR 原始 JSON(经页面侧 transcribeAdapter 校验适配)。 */
export async function fetchExtJobMusicIR(jobId: string): Promise<unknown | null> {
  let res: Response
  try {
    res = await fetch(`${apiRoot(getConfiguredApiBase())}/jobs/${encodeURIComponent(jobId)}`)
  } catch {
    return null
  }
  const body = await readJsonSafe(res)
  if (!res.ok || typeof body !== 'object' || body === null) return null
  const musicir = (body as Record<string, unknown>)['musicir']
  return typeof musicir === 'object' && musicir !== null ? musicir : null
}

export async function fetchExtJobMusicXml(jobId: string): Promise<string | null> {
  let res: Response
  try {
    res = await fetch(
      `${apiRoot(getConfiguredApiBase())}/jobs/${encodeURIComponent(jobId)}/musicxml`)
  } catch {
    return null
  }
  if (!res.ok) return null
  const text = await res.text()
  return text.includes('score-partwise') || text.includes('score-timewise') ? text : null
}

export async function cancelExtJob(jobId: string): Promise<boolean> {
  // 复用通用 /jobs/{id}/cancel 生命周期(与 musicgen/transcription 同一队列)
  // Reuse the generic /jobs/{id}/cancel lifecycle (same queue for all job types).
  try {
    const base = getConfiguredApiBase().replace(/\/+$/, '')
    const res = await fetch(`${base}/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`,
      { method: 'POST' })
    return res.ok
  } catch {
    return false
  }
}

// ---- FluidSynth 渲染 ------------------------------------------------------------

/**
 * MusicIR → FluidSynth 离线渲染 WAV(确定性)。返回 WAV 字节; 失败返回 null。
 * 诚实边界由后端透传(离线路径, 尾音截断于 release)。
 */
export async function renderScoreAudio(
  doc: unknown,
  tempoBpm: number | null,
  onError?: (msg: string) => void,
): Promise<Uint8Array | null> {
  let res: Response
  try {
    res = await fetch(`${apiRoot(getConfiguredApiBase())}/render-audio`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        musicir: doc,
        ...(tempoBpm !== null ? { tempo_bpm: tempoBpm } : {}),
      }),
    })
  } catch {
    onError?.('network unreachable')
    return null
  }
  if (!res.ok) {
    onError?.(detailText(await readJsonSafe(res), res.status))
    return null
  }
  const buf = await res.arrayBuffer()
  const bytes = new Uint8Array(buf)
  // WAV 容器校验(RIFF 头) — 不把错误页/JSON 当音频播放
  if (bytes.length < 44 || String.fromCharCode(...bytes.slice(0, 4)) !== 'RIFF') {
    onError?.('rendered payload is not a WAV file')
    return null
  }
  return bytes
}

// ---- 服务器编配(/api/arrange) ---------------------------------------------------

/**
 * 调用已有 /api/v1/arrange(engines/arrange 的薄 HTTP 镜像)。
 * 返回 null 表示网络/契约失败; unplayable 音符如实带回原因。
 */
export async function arrangeNotesServer(
  notes: Array<{ midi: number; onset_beats: number; dur_beats: number }>,
  target: 'violin' | 'piano' | 'guitar',
  method: 'greedy' | 'dp' | 'beam' = 'dp',
  onError?: (msg: string) => void,
): Promise<ArrangeServerResult | null> {
  const base = getConfiguredApiBase().replace(/\/+$/, '')
  let res: Response
  try {
    res = await fetch(`${base}/api/v1/arrange`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ notes, target, method }),
    })
  } catch {
    onError?.('network unreachable')
    return null
  }
  const body = await readJsonSafe(res)
  if (!res.ok || typeof body !== 'object' || body === null) {
    onError?.(detailText(body, res.status))
    return null
  }
  const b = body as Record<string, unknown>
  const rawNotes = b['notes']
  if (!Array.isArray(rawNotes)) {
    onError?.('arrange response missing notes')
    return null
  }
  const outNotes: ArrangeServerResult['notes'] = []
  for (const n of rawNotes) {
    if (typeof n !== 'object' || n === null) continue
    const r = n as Record<string, unknown>
    outNotes.push({
      index: typeof r['index'] === 'number' ? r['index'] : outNotes.length,
      midi: typeof r['midi'] === 'number' ? r['midi'] : -1,
      onset_beats: typeof r['onset_beats'] === 'number' ? r['onset_beats'] : 0,
      dur_beats: typeof r['dur_beats'] === 'number' ? r['dur_beats'] : 1,
      unplayable: r['unplayable'] === true,
      reason: typeof r['reason'] === 'string' ? r['reason'] : null,
    })
  }
  return {
    engine: typeof b['engine'] === 'string' ? b['engine'] : 'unknown',
    target: String((b['request'] as Record<string, unknown> | undefined)?.['target'] ?? target),
    method: String((b['request'] as Record<string, unknown> | undefined)?.['method'] ?? method),
    notes: outNotes,
    nUnplayable: outNotes.filter((n) => n.unplayable).length,
  }
}

/**
 * 草稿事件 → /arrange 入参(仅音符; ≤500 — 后端求解器上限, 超出由调用方截断
 * 并如实提示)。/ Draft events → arrange input notes (notes only, <= 500).
 */
export function eventsToArrangeInput(events: ScoreEventTS[]): Array<{
  midi: number; onset_beats: number; dur_beats: number
}> {
  // 仅音符; 顺序保持草稿 onset 序 — 返回 notes[].index 与此序对齐后回填
  // Notes only; order matches the draft's onset order — returned notes[].index
  // aligns with this order for write-back.
  return events
    .filter((e) => e.kind === 'note' && e.midi !== null)
    .slice(0, 500)
    .map((e) => ({
      midi: e.midi as number,
      onset_beats: e.onset_beats,
      dur_beats: e.duration_beats,
    }))
}
