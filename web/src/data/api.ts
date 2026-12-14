import type { Analysis, RecordingType, SampleManifest } from './types'

const BASE = import.meta.env.BASE_URL

// 自托管后端地址: VITE_API_BASE_URL 或运行时 Model Hub 注入; 空串 = 纯浏览器本地模式
// Self-hosted backend base URL; empty string means Browser Local Mode only.
const API_BASE: string =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') ?? ''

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
): Promise<AnalysisAcceptedResponse | null> {
  if (!API_BASE) return null
  const form = new FormData()
  form.append('file', params.file)
  form.append('title', params.title)
  form.append('target_note', params.targetNote)
  form.append('recording_type', params.recordingType)
  form.append('a4_hz', String(params.a4Hz))
  try {
    const res = await fetch(`${API_BASE}/api/v1/analysis`, { method: 'POST', body: form })
    if (!res.ok) return null
    return (await res.json()) as AnalysisAcceptedResponse
  } catch {
    return null
  }
}
