// ViolinSense 数据契约 — 与 backend/app/schemas.py (V0.4) 严格对齐,
// 并保留 V0.1 静态样本画廊所需的类型。前端浏览器本地模式与自托管后端
// 共用同一套 Analysis 形状, 保证两条执行路径可互换。
// Data contracts — strictly aligned with backend/app/schemas.py (V0.4),
// plus the V0.1 sample-gallery types. Browser-local and self-hosted paths
// share one Analysis shape so both execution surfaces stay interchangeable.

export type RecordingType = 'single_note' | 'open_string' | 'scale' | 'phrase'
export type Difficulty = 'beginner' | 'intermediate' | 'advanced' | 'error'

// 能力标签(页面上的诚实交付状态标记) — Capability badges (honest delivery state).
export type CapabilityBadge =
  | 'implemented'
  | 'tested'
  | 'backend_required'
  | 'gpu_planned'
  | 'demo_sample'

export interface Sample {
  sample_id: string
  title: string
  recording_type: RecordingType
  target_note_or_scale: string
  target_frequency_hz: number
  duration_sec: number
  difficulty: Difficulty
  tags: string[]
  source_name: string
  license: string
  attribution: string
  source_url: string
  can_show_publicly: boolean
  /** Bar heights 0..100 for the gallery card waveform. */
  waveform: number[]
  /** Analysis file id (file is public/analysis/<analysis>.json). */
  analysis: string
}

export interface SampleManifest {
  samples: Sample[]
}

export interface AnalysisSummary {
  mean_f0_hz: number | null
  median_f0_hz: number | null
  std_f0_hz: number | null
  mean_cents_error: number | null
  median_cents_error: number | null
  voiced_ratio: number
  stable_frames_ratio: number
}

export interface PitchPoint {
  time: number
  f0: number | null // null = unvoiced 帧 / unvoiced frame
  cents: number | null
}

export interface AnalysisSource {
  source_name: string
  source_url: string
  license: string
  attribution: string
  can_show_publicly: boolean
}

// 教学结论分级(后端 Feedback.band 同名) — verdict band, mirrors backend Feedback.band.
export type AnalysisBand = 'excellent' | 'good' | 'developing' | 'needs_work' | 'no_pitch'

export interface Feedback {
  en: string
  zh: string
  band: AnalysisBand
}

export interface VibratoInfo {
  detected: boolean
  rate_hz: number | null
  extent_cents: number | null
}

export interface AnalysisMeta {
  engine: string
  n_frames: number
  n_voiced: number
  sample_rate: number
  target_a4_hz: number
  vibrato: VibratoInfo
  /** 执行面标识: 'browser_local' 或 'server_gpu' — execution surface marker. */
  execution_surface?: string
}

export interface Analysis {
  sample_id: string
  title: string
  engine: string
  recording_type: RecordingType
  target_note: string
  target_frequency_hz: number
  duration_sec: number
  summary: AnalysisSummary
  pitch_curve: PitchPoint[]
  feedback: Feedback
  source: AnalysisSource
  meta: AnalysisMeta
}

// ---- V0.4 自托管后端类型(studioStore / ModelHub / Studio 使用) ----
// ---- V0.4 self-hosted backend types (consumed by studioStore/ModelHub/Studio) ----

/** GET /api/v1/health 响应(契约 §1)。 */
export interface BackendHealth {
  status: string
  version: string
  engines: string[]
  database?: string
  cuda_available?: boolean
}

/** GET /api/v1/models 响应(契约 §1); providers/adapters 为网关探测结果。 */
export interface BackendModelsResponse {
  backend_version: string
  engines: { name: string; available: boolean; detail?: string }[]
  providers?: { id: string; status: string; [key: string]: unknown }[]
  adapters?: { engine_id: string; available: boolean; [key: string]: unknown }[]
}

/** 持久化队列任务记录(backend JobRecord.to_dict 的前端镜像)。 */
export interface JobRecord {
  id: string
  job_type: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'dead_letter'
  priority: number
  payload: Record<string, unknown>
  result?: Record<string, unknown> | null
  error_message?: string | null
  worker_id?: string | null
  attempts: number
  max_attempts: number
  lease_expires_at?: string | null
  heartbeat_at?: string | null
  created_at: string
  updated_at: string
}

// ---- 转谱任务(V0.5-A): 后端公开白名单字段(lease/路径/payload 不出网) ----
export type TranscriptionJobStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'dead_letter'

export interface TranscriptionJobView {
  id: string
  job_type: string
  status: TranscriptionJobStatus
  error_message?: string | null
  created_at?: string
  updated_at?: string
  result?: {
    n_notes?: number | null
    engine?: string | null
    model?: string | null
    has_midi?: boolean
    midi_url?: string
  }
  /** 经后端 MusicIRDocument 校验的转录文档(适配前端类型前为 unknown) */
  musicir?: unknown
}
