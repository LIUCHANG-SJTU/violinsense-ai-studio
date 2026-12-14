export type RecordingType = 'single_note' | 'open_string' | 'scale' | 'phrase'
export type Difficulty = 'beginner' | 'intermediate' | 'advanced' | 'error'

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
  mean_f0_hz: number
  median_f0_hz: number
  std_f0_hz: number
  mean_cents_error: number
  median_cents_error: number
  voiced_ratio: number
  stable_frames_ratio: number
}

export interface PitchPoint {
  time: number
  f0: number
  cents: number
}

export interface AnalysisSource {
  source_name: string
  source_url: string
  license: string
  attribution: string
  can_show_publicly: boolean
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
  feedback: { en: string; zh: string }
  source: AnalysisSource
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
