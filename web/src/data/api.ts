import type { Analysis, JobRecord, RecordingType, SampleManifest } from './types'
import type {
    BackendHealth,
    BackendModelsResponse,
    TranscriptionJobView,
} from './types'
import { parseTranscriptionJobResponse } from './transcriptionParser'

const BASE = import.meta.env.BASE_URL

const CONFIG_KEY = 'violinsense_api_base'
const LOCAL_ANALYSES_KEY = 'violinsense_local_analyses_v04'

// 自托管后端地址解析: localStorage 运行时覆盖(Model Hub 页面注入)优先,
// 其次 VITE_API_BASE_URL; 均为空 = 纯浏览器本地模式。
// Resolved backend base: localStorage override first (Runtime Model Hub),
// then VITE_API_BASE_URL; empty = pure Browser Local Mode.
export function getConfiguredApiBase(): string {
  try {
    const stored = localStorage.getItem(CONFIG_KEY)
    if (stored !== null) return stored.replace(/\/$/, '')
  } catch {
    // localStorage 不可用(隐私模式等) — 忽略, 回退编译期配置
    // localStorage unavailable (private mode etc.) — fall through to build-time value
  }
  return ((import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '').replace(/\/$/, '')
}

export function setConfiguredApiBase(url: string): void {
  try {
    if (url) localStorage.setItem(CONFIG_KEY, url.replace(/\/$/, ''))
    else localStorage.removeItem(CONFIG_KEY)
  } catch {
    // 同上, 存储不可用时静默 — 配置仅在当前会话生效
    // Storage unavailable; the override then only lives for this session.
  }
}

/** Load the public sample manifest. */
export async function fetchManifest(): Promise<SampleManifest> {
  const res = await fetch(`${BASE}samples/manifest.json`)
  if (!res.ok) throw new Error(`Failed to load manifest (${res.status})`)
  return (await res.json()) as SampleManifest
}

/** Load a single pre-computed analysis by sample id. */
export async function fetchAnalysis(id: string): Promise<Analysis> {
  const res = await fetch(`${BASE}analysis/${id}.json`)
  if (!res.ok) throw new Error(`Failed to load analysis (${res.status})`)
  return (await res.json()) as Analysis
}

export interface UploadAudioParams {
  file: File
  title: string
  targetNote: string
  recordingType: RecordingType
  a4Hz: number
}

export interface AnalysisAcceptedResponse {
  analysis_id: string
  analysis: Analysis
}

/**
 * 上传录音到自托管后端做真实声学分析(契约见 docs/API_CONTRACT.md §2)。
 * 失败(未配置/网络错误/非 2xx)时返回 null, 由调用方回退浏览器本地 DSP。
 * Upload the recording to the self-hosted backend for real acoustic analysis.
 * Returns null on any failure so the caller can fall back to browser-local DSP.
 */
export async function uploadAudioToBackend(
  params: UploadAudioParams,
  apiBase: string = getConfiguredApiBase(),
): Promise<AnalysisAcceptedResponse | null> {
  if (!apiBase) return null
  const form = new FormData()
  form.append('file', params.file)
  form.append('title', params.title)
  form.append('target_note', params.targetNote)
  form.append('recording_type', params.recordingType)
  form.append('a4_hz', String(params.a4Hz))
  try {
    const res = await fetch(`${apiBase}/api/v1/analysis`, { method: 'POST', body: form })
    if (!res.ok) return null
    return (await res.json()) as AnalysisAcceptedResponse
  } catch {
    return null
  }
}

/**
 * 探测后端健康状态(契约 §1)。任何失败返回 null — 调用方据此进入本地模式。
 * Probe backend health (contract §1); null on any failure → local mode.
 */
export async function probeBackendHealth(apiBase: string): Promise<BackendHealth | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/health`)
    if (!res.ok) return null
    return (await res.json()) as BackendHealth
  } catch {
    return null
  }
}

/**
 * 探测后端模型可用性(契约 §1 /models)。失败返回 null。
 * Probe backend model availability (contract §1 /models); null on failure.
 */
export async function probeBackendModels(apiBase: string): Promise<BackendModelsResponse | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/models`)
    if (!res.ok) return null
    return (await res.json()) as BackendModelsResponse
  } catch {
    return null
  }
}

// ---- 本地已保存分析(localStorage; Browser Local Mode 的持久层) ----
// ---- Locally saved analyses (localStorage persistence for local mode) ----

export function getSavedLocalAnalyses(): Record<string, Analysis> {
  try {
    const raw = localStorage.getItem(LOCAL_ANALYSES_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as Record<string, Analysis>
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

export function saveLocalAnalysis(analysis: Analysis): void {
  try {
    const all = getSavedLocalAnalyses()
    all[analysis.sample_id] = analysis
    localStorage.setItem(LOCAL_ANALYSES_KEY, JSON.stringify(all))
  } catch {
    // 存储满/不可用时静默失败 — 分析结果仍保留在当前会话 state 中
    // Quota/unavailable storage: stay silent; the in-session state keeps it.
  }
}

export interface SubmitGenerationParams {
  prompt: string
  lyrics?: string
  bpm?: number
  key?: string
  duration_sec?: number
  seed?: number | null
  mode?: 'backing_track' | 'style_variation' | 'full_arrangement'
  idempotency_key?: string
}

export interface GenerationJobResponse {
  job_id: string
  status: string
  gpu_worker_ready: boolean
  honest_notice: string
  job: JobRecord
}

/**
 * 提交 GPU 音乐生成任务(契约 §4)。失败返回 null, UI 显示诚实提示。
 * Submit an async GPU generation job (contract §4); null on failure.
 */
export async function submitGenerationJob(
  params: SubmitGenerationParams,
  apiBase: string = getConfiguredApiBase(),
): Promise<GenerationJobResponse | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/generation`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(params),
    })
    if (!res.ok) return null
    return (await res.json()) as GenerationJobResponse
  } catch {
    return null
  }
}

export interface MaestroRequestParams {
  question: string
  instrument: 'violin' | 'piano' | 'guitar'
  language: 'en' | 'zh'
  preferred_provider?: string
  evidence?: Record<string, unknown>
}

export interface MaestroResponse {
  // 后端网关对 reply 提供中英双语(Maestro.tsx 按 lang 取 .zh/.en)
  // The gateway returns a bilingual reply; Maestro.tsx picks .zh/.en by lang.
  reply: { en: string; zh: string }
  provider: string
  provider_used?: string
  grounded?: boolean
  [key: string]: unknown
}

/**
 * 证据型导师问答(契约 §5; 实际路由为 /maestro/feedback)。
 * 无 API key 时后端以 deterministic-maestro 诚实回退。
 * Evidence-grounded maestro Q&A (contract §5; actual route /maestro/feedback).
 * Without API keys the backend honestly falls back to deterministic-maestro.
 */
export async function requestBackendMaestro(
  params: MaestroRequestParams,
  apiBase: string = getConfiguredApiBase(),
): Promise<MaestroResponse | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/maestro/feedback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(params),
    })
    if (!res.ok) return null
    return (await res.json()) as MaestroResponse
  } catch {
    return null
  }
}

// ---------------------------------------------------------------------------
// 智能转谱客户端(V0.5-A): 音频上传 → PG 队列 → Basic Pitch Worker
// 诚实约定: 后端未配置/网络失败一律返回 null, 由调用方给出明确提示;
// 绝不伪造任务进度、Worker 在线状态或转录结果。
// ---------------------------------------------------------------------------

export interface TranscribeAudioParams {
  file: File
  instrument: string
  idempotencyKey?: string
}

export interface TranscribeSubmitResponse {
  job_id: string
  status: string
  honest_notice?: string
}

export async function transcribeAudioFile(
  params: TranscribeAudioParams,
  apiBase: string = getConfiguredApiBase(),
): Promise<TranscribeSubmitResponse | null> {
  if (!apiBase) return null
  const form = new FormData()
  form.append('file', params.file)
  form.append('instrument', params.instrument)
  if (params.idempotencyKey) form.append('idempotency_key', params.idempotencyKey)
  try {
    const res = await fetch(`${apiBase}/api/v1/transcribe`, {
      method: 'POST',
      body: form,
    })
    if (!res.ok) return null
    return (await res.json()) as TranscribeSubmitResponse
  } catch {
    return null
  }
}

export async function fetchTranscriptionJob(
  jobId: string,
  apiBase: string = getConfiguredApiBase(),
): Promise<TranscriptionJobView | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/transcription/${jobId}`)
    if (!res.ok) return null
    return parseTranscriptionJobResponse(await res.json())
  } catch {
    return null
  }
}

export async function cancelTranscriptionJob(
  jobId: string,
  apiBase: string = getConfiguredApiBase(),
): Promise<boolean> {
  if (!apiBase) return false
  try {
    const res = await fetch(`${apiBase}/api/v1/jobs/${jobId}/cancel`, {
      method: 'POST',
    })
    return res.ok
  } catch {
    return false
  }
}

export async function fetchTranscriptionMidi(
  jobId: string,
  apiBase: string = getConfiguredApiBase(),
): Promise<Uint8Array | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/transcription/${jobId}/midi`)
    if (!res.ok) return null
    return new Uint8Array(await res.arrayBuffer())
  } catch {
    return null
  }
}

// ---------------------------------------------------------------------------
// Score Studio(B1): 转录 MusicIR 读取/音符编辑 + MIDI/MusicXML 导出
// 诚实约定: 后端未配置/网络失败/非 2xx 一律返回 null, 不伪造乐谱数据;
// 只读已成功转录的产物(OMR / Transkun 引擎当前 unavailable, 无合成回退)。
// Score Studio (B1): transcription MusicIR read/note-edit + MIDI/MusicXML
// export. Backend unconfigured / network failure / non-2xx → null; only
// succeeded transcription artifacts are served (OMR & Transkun unavailable,
// no synthetic fallback).
// ---------------------------------------------------------------------------

export interface ScoreStudioNoteOp {
  op: 'set_pitch' | 'delete' | 'add'
  event_id?: string
  pitch?: number
  onset_beats?: number
  duration_beats?: number
}

export interface ScoreStudioTranscriptionView {
  job_id: string
  status: string
  edited: boolean
  musicir: unknown
  exports?: { midi_url: string; musicxml_url: string }
}

export async function fetchScoreStudioTranscription(
  jobId: string,
  apiBase: string = getConfiguredApiBase(),
): Promise<ScoreStudioTranscriptionView | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/score-studio/transcriptions/${jobId}`)
    if (!res.ok) return null
    return (await res.json()) as ScoreStudioTranscriptionView
  } catch {
    return null
  }
}

export async function updateScoreStudioNotes(
  jobId: string,
  ops: ScoreStudioNoteOp[],
  apiBase: string = getConfiguredApiBase(),
): Promise<ScoreStudioTranscriptionView | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/score-studio/transcriptions/${jobId}/notes`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ops }),
    })
    if (!res.ok) return null
    return (await res.json()) as ScoreStudioTranscriptionView
  } catch {
    return null
  }
}

export async function exportScoreStudioMidi(
  jobId: string,
  apiBase: string = getConfiguredApiBase(),
): Promise<Uint8Array | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(`${apiBase}/api/v1/score-studio/transcriptions/${jobId}/export/midi`)
    if (!res.ok) return null
    return new Uint8Array(await res.arrayBuffer())
  } catch {
    return null
  }
}

export async function exportScoreStudioMusicXml(
  jobId: string,
  apiBase: string = getConfiguredApiBase(),
): Promise<string | null> {
  if (!apiBase) return null
  try {
    const res = await fetch(
      `${apiBase}/api/v1/score-studio/transcriptions/${jobId}/export/musicxml`,
    )
    if (!res.ok) return null
    return await res.text()
  } catch {
    return null
  }
}
