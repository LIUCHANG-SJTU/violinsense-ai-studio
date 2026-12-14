import type { Analysis, AnalysisBand, PitchPoint, RecordingType } from '../data/types'

const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
const STEP_SEMI: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }

export function midiToHz(midi: number, a4Hz = 440): number {
  return a4Hz * Math.pow(2, (midi - 69) / 12)
}

export function hzToMidi(hz: number, a4Hz = 440): number {
  return 69 + 12 * Math.log2(hz / a4Hz)
}

export function midiToNoteName(midi: number): string {
  const rounded = Math.round(midi)
  const octave = Math.floor(rounded / 12) - 1
  const name = NOTE_NAMES[((rounded % 12) + 12) % 12]
  return `${name}${octave}`
}

export function noteNameToMidi(name: string): number {
  const clean = name.trim()
  const match = clean.match(/^([A-Ga-g])([#b]?)(-?\d+)$/)
  if (!match) return 69
  const step = STEP_SEMI[match[1].toUpperCase()] ?? 9
  const alter = match[2] === '#' ? 1 : match[2] === 'b' ? -1 : 0
  const octave = parseInt(match[3], 10)
  return (octave + 1) * 12 + step + alter
}

export function centsDiff(f0Hz: number, targetHz: number): number {
  return 1200 * Math.log2(f0Hz / targetHz)
}

/**
 * Pure TypeScript YIN fundamental frequency estimator with cumulative mean
 * normalized difference (CMNDF) and parabolic interpolation.
 * Runs cleanly in real-time Web Audio callbacks and offline WAV decoding.
 */
export function detectPitchYIN(
  buffer: Float32Array,
  sampleRate: number,
  options?: { minHz?: number; maxHz?: number; threshold?: number; minRms?: number },
): { f0: number | null; confidence: number; rms: number } {
  const minHz = options?.minHz ?? 80
  const maxHz = options?.maxHz ?? 1600
  const threshold = options?.threshold ?? 0.14
  const minRms = options?.minRms ?? 0.01

  let sumSq = 0
  for (let i = 0; i < buffer.length; i++) sumSq += buffer[i] * buffer[i]
  const rms = Math.sqrt(sumSq / Math.max(1, buffer.length))
  if (rms < minRms) return { f0: null, confidence: 0, rms }

  const maxTau = Math.min(Math.floor(buffer.length / 2), Math.floor(sampleRate / minHz))
  const minTau = Math.max(2, Math.floor(sampleRate / maxHz))
  if (maxTau <= minTau + 2) return { f0: null, confidence: 0, rms }

  const diff = new Float32Array(maxTau)
  for (let tau = 1; tau < maxTau; tau++) {
    let sum = 0
    for (let i = 0; i < maxTau; i++) {
      const d = buffer[i] - buffer[i + tau]
      sum += d * d
    }
    diff[tau] = sum
  }

  const cmndf = new Float32Array(maxTau)
  cmndf[0] = 1
  let running = 0
  for (let tau = 1; tau < maxTau; tau++) {
    running += diff[tau]
    cmndf[tau] = running > 0 ? (diff[tau] * tau) / running : 1
  }

  let tauEst = -1
  for (let tau = minTau; tau < maxTau - 1; tau++) {
    if (cmndf[tau] < threshold) {
      while (tau + 1 < maxTau - 1 && cmndf[tau + 1] < cmndf[tau]) tau++
      tauEst = tau
      break
    }
  }

  if (tauEst < 0) {
    // Fallback to global minimum if reasonably periodic
    let minVal = 1
    let minIdx = -1
    for (let tau = minTau; tau < maxTau - 1; tau++) {
      if (cmndf[tau] < minVal) {
        minVal = cmndf[tau]
        minIdx = tau
      }
    }
    if (minIdx > 0 && minVal < 0.28) {
      tauEst = minIdx
    } else {
      return { f0: null, confidence: 0, rms }
    }
  }

  // Parabolic interpolation around tauEst
  const s0 = cmndf[tauEst - 1]
  const s1 = cmndf[tauEst]
  const s2 = cmndf[tauEst + 1]
  const denom = 2 * (2 * s1 - s2 - s0)
  const betterTau = Math.abs(denom) > 1e-8 ? tauEst + (s2 - s0) / denom : tauEst

  const f0 = sampleRate / betterTau
  if (!Number.isFinite(f0) || f0 < minHz || f0 > maxHz) {
    return { f0: null, confidence: 0, rms }
  }
  return { f0, confidence: Math.max(0, Math.min(1, 1 - cmndf[tauEst])), rms }
}

function median(vals: number[]): number {
  if (!vals.length) return 0
  const s = [...vals].sort((a, b) => a - b)
  const mid = Math.floor(s.length / 2)
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2
}

/**
 * Full offline browser analysis of a decoded AudioBuffer using YIN pitch tracking,
 * median pitch-center estimation, and zero-crossing vibrato detection.
 */
export function analyzeAudioBuffer(params: {
  buffer: AudioBuffer
  title: string
  targetNote: string
  recordingType: RecordingType
  a4Hz?: number
  sourceName?: string
}): Analysis {
  const a4Hz = params.a4Hz ?? 440
  const targetMidi = noteNameToMidi(params.targetNote || 'A4')
  const targetHz = midiToHz(targetMidi, a4Hz)
  const sr = params.buffer.sampleRate
  const ch0 = params.buffer.getChannelData(0)

  const frameSize = 2048
  const hopSize = Math.max(256, Math.floor(sr * 0.02)) // 20ms hop
  const points: PitchPoint[] = []

  for (let start = 0; start + frameSize <= ch0.length; start += hopSize) {
    const slice = ch0.subarray(start, start + frameSize)
    const { f0 } = detectPitchYIN(slice, sr, { minHz: 110, maxHz: 1800 })
    const time = Number(((start + frameSize / 2) / sr).toFixed(3))
    if (f0 !== null) {
      let c: number
      if (params.recordingType === 'scale' || params.recordingType === 'phrase') {
        const nearestMidi = Math.round(hzToMidi(f0, a4Hz))
        c = centsDiff(f0, midiToHz(nearestMidi, a4Hz))
      } else {
        c = centsDiff(f0, targetHz)
      }
      points.push({
        time,
        f0: Number(f0.toFixed(2)),
        cents: Number(c.toFixed(2)),
      })
    } else {
      points.push({ time, f0: null, cents: null })
    }
  }

  const voiced = points.filter((p): p is { time: number; f0: number; cents: number } => p.f0 !== null && p.cents !== null)
  const voicedRatio = points.length ? voiced.length / points.length : 0

  const f0s = voiced.map((p) => p.f0)
  const centsArr = voiced.map((p) => p.cents)

  const meanF0 = f0s.length ? f0s.reduce((a, b) => a + b, 0) / f0s.length : null
  const medF0 = f0s.length ? median(f0s) : null
  const stdF0 =
    meanF0 !== null && f0s.length > 1
      ? Math.sqrt(f0s.reduce((acc, v) => acc + (v - meanF0) ** 2, 0) / f0s.length)
      : null
  const meanCents = centsArr.length ? centsArr.reduce((a, b) => a + b, 0) / centsArr.length : null
  const medCents = centsArr.length ? median(centsArr) : null
  const stableFrames = voiced.filter((p) => Math.abs(p.cents) <= 15).length
  const stableRatio = voiced.length ? stableFrames / voiced.length : 0

  // Vibrato estimation on detrended cents
  let vibDetected = false
  let vibRate: number | null = null
  let vibExtent: number | null = null
  if (voiced.length >= 18 && medCents !== null) {
    const det = centsArr.map((c) => c - medCents)
    const sorted = [...det].sort((a, b) => a - b)
    const p05 = sorted[Math.floor(0.05 * (sorted.length - 1))]
    const p95 = sorted[Math.floor(0.95 * (sorted.length - 1))]
    const extent = p95 - p05
    let zc = 0
    for (let i = 1; i < det.length; i++) {
      if ((det[i - 1] <= 0 && det[i] > 0) || (det[i - 1] >= 0 && det[i] < 0)) zc++
    }
    const span = Math.max(0.1, voiced[voiced.length - 1].time - voiced[0].time)
    const rate = zc / 2 / span
    if (extent >= 16 && rate >= 3.5 && rate <= 9.0 && span >= 0.4) {
      vibDetected = true
      vibRate = Number(rate.toFixed(2))
      vibExtent = Number(extent.toFixed(1))
    }
  }

  let en = ''
  let zh = ''
  let band: AnalysisBand = 'no_pitch'
  if (medCents === null || voicedRatio < 0.08) {
    en = 'No stable pitched signal detected. Check microphone distance or try a clearer solo take.'
    zh = '未检测到稳定音高信号。请检查麦克风距离或上传更清晰的单乐器录音。'
  } else if (Math.abs(medCents) <= 8) {
    band = 'excellent'
    en = `Intonation center is tightly locked (${medCents >= 0 ? '+' : ''}${medCents.toFixed(1)} cents median) with ${(stableRatio * 100).toFixed(0)}% of frames within ±15 cents.${vibDetected ? ` Expressive vibrato measured at ${vibRate} Hz (±${vibExtent} cents).` : ''}`
    zh = `音准中心锁定非常准确（中位偏差 ${medCents >= 0 ? '+' : ''}${medCents.toFixed(1)} 音分），${(stableRatio * 100).toFixed(0)}% 帧落在 ±15 音分内。${vibDetected ? `检测到自然揉弦：${vibRate} Hz（±${vibExtent} 音分）。` : ''}`
  } else if (Math.abs(medCents) <= 18) {
    band = 'good'
    const dirEn = medCents > 0 ? 'slightly sharp' : 'slightly flat'
    const dirZh = medCents > 0 ? '略偏高' : '略偏低'
    en = `Pitch center sits ${dirEn} (${medCents >= 0 ? '+' : ''}${medCents.toFixed(1)} cents). Anchor against an open-string drone for 5 minutes to tighten the frame.`
    zh = `整体音高中心${dirZh}（${medCents >= 0 ? '+' : ''}${medCents.toFixed(1)} 音分）。建议配合空弦持续音慢练 5 分钟以稳定左手手型。`
  } else {
    band = 'needs_work'
    const dirEn = medCents > 0 ? 'sharp' : 'flat'
    const dirZh = medCents > 0 ? '明显偏高' : '明显偏低'
    en = `Intonation drifts ${dirEn} by ${medCents >= 0 ? '+' : ''}${medCents.toFixed(1)} cents. Check instrument tuning (A4=${a4Hz} Hz) and isolate slow detached bows.`
    zh = `音准${dirZh}（${medCents >= 0 ? '+' : ''}${medCents.toFixed(1)} 音分）。请先校准乐器空弦（A4=${a4Hz} Hz），再用慢速分弓逐音核对。`
  }

  const sampleId = `local_${Date.now().toString(36)}`
  return {
    sample_id: sampleId,
    title: params.title || 'Browser Recording Analysis',
    engine: 'browser-yin-ts',
    recording_type: params.recordingType,
    target_note: params.targetNote || 'A4',
    target_frequency_hz: Number(targetHz.toFixed(2)),
    duration_sec: Number(params.buffer.duration.toFixed(2)),
    summary: {
      mean_f0_hz: meanF0 !== null ? Number(meanF0.toFixed(2)) : null,
      median_f0_hz: medF0 !== null ? Number(medF0.toFixed(2)) : null,
      std_f0_hz: stdF0 !== null ? Number(stdF0.toFixed(2)) : null,
      mean_cents_error: meanCents !== null ? Number(meanCents.toFixed(2)) : null,
      median_cents_error: medCents !== null ? Number(medCents.toFixed(2)) : null,
      voiced_ratio: Number(voicedRatio.toFixed(3)),
      stable_frames_ratio: Number(stableRatio.toFixed(3)),
    },
    pitch_curve: points,
    feedback: { en, zh, band },
    source: {
      source_name: params.sourceName || 'Local Browser Audio (Web Audio YIN)',
      source_url: '',
      license: 'User-Owned Local Recording',
      attribution: 'Analyzed locally in your browser — audio never left this device.',
      can_show_publicly: false,
    },
    meta: {
      engine: 'browser-yin-ts',
      n_frames: points.length,
      n_voiced: voiced.length,
      sample_rate: sr,
      target_a4_hz: a4Hz,
      vibrato: {
        detected: vibDetected,
        rate_hz: vibRate,
        extent_cents: vibExtent,
      },
      execution_surface: 'browser_local',
    },
  }
}

/**
 * Deterministic polyphonic Web Audio synthesizer supporting Violin, Piano, Guitar,
 * Metronome clicks, and adaptive backing chords.
 */
export class StudioSynth {
  private ctx: AudioContext | null = null

  private ensureCtx(): AudioContext {
    if (!this.ctx) {
      const AC = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      this.ctx = new AC()
    }
    if (this.ctx.state === 'suspended') {
      void this.ctx.resume()
    }
    return this.ctx
  }

  public playNote(
    midi: number,
    durationSec = 0.6,
    instrument: 'violin' | 'piano' | 'guitar' = 'violin',
    velocity = 0.7,
    delaySec = 0,
  ): void {
    const ctx = this.ensureCtx()
    const now = ctx.currentTime + delaySec
    const freq = midiToHz(midi)
    const gain = ctx.createGain()
    const filter = ctx.createBiquadFilter()

    const osc = ctx.createOscillator()
    if (instrument === 'violin') {
      osc.type = 'sawtooth'
      filter.type = 'lowpass'
      filter.frequency.setValueAtTime(Math.min(3400, freq * 5.2), now)
      gain.gain.setValueAtTime(0.0001, now)
      gain.gain.linearRampToValueAtTime(0.18 * velocity, now + 0.06)
      gain.gain.setValueAtTime(0.15 * velocity, now + Math.max(0.08, durationSec - 0.08))
      gain.gain.exponentialRampToValueAtTime(0.0001, now + durationSec)
    } else if (instrument === 'piano') {
      osc.type = 'triangle'
      filter.type = 'lowpass'
      filter.frequency.setValueAtTime(Math.min(4800, freq * 7), now)
      gain.gain.setValueAtTime(0.0001, now)
      gain.gain.linearRampToValueAtTime(0.24 * velocity, now + 0.012)
      gain.gain.exponentialRampToValueAtTime(0.0001, now + Math.max(0.25, durationSec * 1.15))
    } else {
      // Plucked guitar voice
      osc.type = 'triangle'
      filter.type = 'lowpass'
      filter.frequency.setValueAtTime(Math.min(3600, freq * 6), now)
      filter.frequency.exponentialRampToValueAtTime(Math.max(450, freq * 1.8), now + durationSec)
      gain.gain.setValueAtTime(0.0001, now)
      gain.gain.linearRampToValueAtTime(0.22 * velocity, now + 0.008)
      gain.gain.exponentialRampToValueAtTime(0.0001, now + Math.max(0.3, durationSec))
    }

    osc.frequency.setValueAtTime(freq, now)
    osc.connect(filter)
    filter.connect(gain)
    gain.connect(ctx.destination)
    osc.start(now)
    osc.stop(now + durationSec + 0.08)
  }

  public playChord(midis: number[], durationSec = 0.85, velocity = 0.45): void {
    for (const m of midis) {
      this.playNote(m, durationSec, 'piano', velocity)
    }
  }

  public playClick(accent = false): void {
    const ctx = this.ensureCtx()
    const now = ctx.currentTime
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.type = 'sine'
    osc.frequency.setValueAtTime(accent ? 1320 : 880, now)
    gain.gain.setValueAtTime(0.18, now)
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.045)
    osc.connect(gain)
    gain.connect(ctx.destination)
    osc.start(now)
    osc.stop(now + 0.05)
  }
}

export const studioSynth = new StudioSynth()

/**
 * Compute real-time FFT acoustic screening metrics for Instrument Doctor:
 * spectral centroid (brightness), dominant resonance peak (Hz), and tonal ratio.
 */
export function computeSpectralMetrics(
  freqData: Uint8Array,
  sampleRate: number,
  fftSize: number,
): { centroidHz: number; peakHz: number; tonalRatio: number; wolfRisk: boolean } {
  const binHz = sampleRate / fftSize
  let weightedSum = 0
  let totalMag = 0
  let maxMag = 0
  let maxBin = 0

  for (let i = 2; i < freqData.length; i++) {
    const mag = freqData[i]
    const hz = i * binHz
    weightedSum += hz * mag
    totalMag += mag
    if (mag > maxMag) {
      maxMag = mag
      maxBin = i
    }
  }

  const centroidHz = totalMag > 0 ? weightedSum / totalMag : 0
  const peakHz = maxBin * binHz
  const avgMag = totalMag / Math.max(1, freqData.length - 2)
  const tonalRatio = avgMag > 0 ? Math.min(1, maxMag / (avgMag * 8)) : 0
  // Classic violin/cello wolf-tone region near F#/G# (~185-215 Hz or ~370-420 Hz) with extreme narrow resonance
  const wolfRisk =
    maxMag > 160 &&
    tonalRatio > 0.78 &&
    ((peakHz >= 180 && peakHz <= 215) || (peakHz >= 365 && peakHz <= 425))

  return {
    centroidHz: Math.round(centroidHz),
    peakHz: Math.round(peakHz),
    tonalRatio: Number(tonalRatio.toFixed(2)),
    wolfRisk,
  }
}
