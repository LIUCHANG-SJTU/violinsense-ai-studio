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
