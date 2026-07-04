// Generates mock analysis JSON + sample manifest for the ViolinSense AI V0 frontend.
//   node scripts/gen_mock_analysis.mjs
// Mock data only — NOT real analysis output. Stats (mean/median/std/stable-ratio)
// are computed from each hand-authored cents curve so every card is internally consistent.

import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const PUB = join(__dirname, '..', 'public')
const SAMPLES_DIR = join(PUB, 'samples')
const ANALYSIS_DIR = join(PUB, 'analysis')
mkdirSync(SAMPLES_DIR, { recursive: true })
mkdirSync(ANALYSIS_DIR, { recursive: true })

const PLACEHOLDER_SOURCE = 'Mock public-sample placeholder / 公开样例占位数据'
const PLACEHOLDER_LICENSE =
  'Placeholder — replace with verified CC0/public-domain sample before public release / 占位数据——公开发布前需替换为已核验的 CC0 / 公共领域样例'
const PLACEHOLDER_ATTRIBUTION = 'Placeholder attribution / 占位署名'

const f0fromCents = (cents, target) => target * Math.pow(2, cents / 1200)

const mean = (xs) => xs.reduce((a, b) => a + b, 0) / xs.length
const median = (xs) => {
  const s = [...xs].sort((a, b) => a - b)
  const m = Math.floor(s.length / 2)
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}
const std = (xs) => {
  const m = mean(xs)
  return Math.sqrt(mean(xs.map((x) => (x - m) ** 2)))
}
const round = (x, d = 2) => Number(x.toFixed(d))

function buildCurve(target, centsSeq, dt = 0.25, t0 = 0.0) {
  return centsSeq.map((c, i) => {
    const time = round(t0 + i * dt, 2)
    return { time, cents: round(c, 1), f0: round(f0fromCents(c, target), 2) }
  })
}

function summarize(curve, voicedRatio) {
  const f0s = curve.map((p) => p.f0)
  const cents = curve.map((p) => p.cents)
  return {
    mean_f0_hz: round(mean(f0s), 1),
    median_f0_hz: round(median(f0s), 1),
    std_f0_hz: round(std(f0s), 2),
    mean_cents_error: round(mean(cents), 2),
    median_cents_error: round(median(cents), 2),
    voiced_ratio: voicedRatio,
    stable_frames_ratio: round(cents.filter((c) => Math.abs(c) <= 10).length / cents.length, 3),
  }
}

// Each sample: metadata + cents curve + voicing + bilingual rule-based feedback.
const SAMPLES = [
  {
    meta: {
      sample_id: 'a4_sustain',
      title: 'A4 Sustain',
      recording_type: 'single_note',
      target_note_or_scale: 'A4 (440 Hz)',
      target_frequency_hz: 440,
      duration_sec: 4.2,
      difficulty: 'beginner',
      tags: ['PITCH_TRACKING', 'STABLE_PITCH'],
      source_name: PLACEHOLDER_SOURCE,
      license: PLACEHOLDER_LICENSE,
      attribution: PLACEHOLDER_ATTRIBUTION,
      source_url: '#',
      can_show_publicly: true,
      waveform: [20, 40, 60, 80, 100, 80, 60, 40, 20, 40, 60, 80, 100, 80, 60, 40, 20],
    },
    cents: [-3, 1, 2, 0, -1, 2, 3, 1, -2, 0, 2, 1, -1, 1, 0, -2, 0],
    voiced: 0.98,
    feedback: {
      en: 'Average pitch sits within ±1 cent of A4 and voicing is near-continuous. The light vibrato is healthy — no action needed.',
      zh: '平均音高在 A4 的 ±1 音分以内，发声近乎连续。轻微揉弦属正常 —— 无需调整。',
    },
  },
  {
    meta: {
      sample_id: 'open_string_g',
      title: 'G-String Open',
      recording_type: 'open_string',
      target_note_or_scale: 'G3 (196 Hz)',
      target_frequency_hz: 196,
      duration_sec: 6.8,
      difficulty: 'beginner',
      tags: ['OPEN_STRING', 'PITCH_TRACKING'],
      source_name: PLACEHOLDER_SOURCE,
      license: PLACEHOLDER_LICENSE,
      attribution: PLACEHOLDER_ATTRIBUTION,
      source_url: '#',
      can_show_publicly: true,
      waveform: [30, 50, 70, 90, 70, 50, 30, 50, 70, 90, 70, 50, 30, 50, 70, 90],
    },
    cents: [1, 2, 2, 3, 3, 4, 3, 2, 3, 3, 2, 2, 1, 2, 3, 3, 2, 1, 2, 3, 2, 2, 1, 2, 3, 2, 1],
    voiced: 0.95,
    feedback: {
      en: 'G3 holds steadily with a slight upward drift (+2–4 cents). Check the open G is not being nudged sharp by the left hand.',
      zh: 'G3 稳定保持，有轻微偏高漂移 (+2~4 音分)。检查空 G 是否被左手带高。',
    },
  },
  {
    meta: {
      sample_id: 'a_major_scale',
      title: 'A Major Scale',
      recording_type: 'scale',
      target_note_or_scale: 'A major (root A3, 220 Hz)',
      target_frequency_hz: 220,
      duration_sec: 12.5,
      difficulty: 'intermediate',
      tags: ['SCALE', 'PITCH_TRACKING'],
      source_name: PLACEHOLDER_SOURCE,
      license: PLACEHOLDER_LICENSE,
      attribution: PLACEHOLDER_ATTRIBUTION,
      source_url: '#',
      can_show_publicly: true,
      waveform: [100, 18, 18, 100, 18, 18, 100, 18, 18, 100, 18, 18, 100, 18, 18, 100, 18, 18],
    },
    // Steps of an A major scale, each note ~1.5s (dt 0.5, 8 notes × 3 frames)
    cents: [
      2, 2, 1, // A
      3, 4, 3, // B
      1, 2, 2, // C#
      4, 5, 4, // D
      3, 3, 2, // E
      6, 7, 6, // F#
      8, 9, 8, // G#
      5, 4, 3, // A (high)
    ],
    voiced: 0.86,
    feedback: {
      en: 'Scale steps are recognizable; the high notes (F#–G#–A) drift progressively sharp. Slow the tempo and isolate the upper tetrachord with a drone.',
      zh: '音阶清晰可辨；高音 (F#–G#–A) 逐步偏高。放慢速度，用持续音单独练习高音四音组。',
    },
  },
  {
    meta: {
      sample_id: 'short_phrase',
      title: 'Short Phrase',
      recording_type: 'phrase',
      target_note_or_scale: 'Mozart K.216, Mvt.1 excerpt',
      target_frequency_hz: 440,
      duration_sec: 8.1,
      difficulty: 'intermediate',
      tags: ['PHRASE', 'TIMBRE_ANALYSIS'],
      source_name: PLACEHOLDER_SOURCE,
      license: PLACEHOLDER_LICENSE,
      attribution: PLACEHOLDER_ATTRIBUTION,
      source_url: '#',
      can_show_publicly: true,
      waveform: [40, 80, 100, 60, 90, 30, 70, 40, 90, 60, 30, 80],
    },
    cents: [3, 5, 4, 6, 8, 5, 3, 7, 9, 6, 4, 5, 8, 6, 4, 3, 5, 7, 6, 4, 3, 5, 4, 3],
    voiced: 0.82,
    feedback: {
      en: 'Phrasing is musical, but intonation loosens through the fast run (bars 9–12). Practice the run slowly with a tonic drone, then bring the tempo back up.',
      zh: '乐句有音乐性，但快速跑句 (9–12 小节) 音准松动。先用主音持续音慢练跑句，再恢复速度。',
    },
  },
  {
    meta: {
      sample_id: 'hard_case',
      title: 'Hard Case',
      recording_type: 'phrase',
      target_note_or_scale: 'Intonation fluctuation (error demo)',
      target_frequency_hz: 440,
      duration_sec: 5.5,
      difficulty: 'error',
      tags: ['CENTS_ERROR', 'UNSTABLE'],
      source_name: PLACEHOLDER_SOURCE,
      license: PLACEHOLDER_LICENSE,
      attribution: PLACEHOLDER_ATTRIBUTION,
      source_url: '#',
      can_show_publicly: true,
      waveform: [20, 80, 10, 100, 40, 90, 30, 60, 15, 85, 25, 70],
    },
    cents: [-8, 14, -20, 28, -6, 22, -30, 18, -12, 26, -4, 16, -22, 10, -2, 24, -16, 8, -28, 12, -6, 20],
    voiced: 0.68,
    feedback: {
      en: 'Voiced ratio is low and cents error swings widely (±30 cents). This is an intentionally noisy, unstable case — re-record in a quieter room and isolate a single voice.',
      zh: '发声比偏低，音分误差大幅摆动 (±30 音分)。这是故意的嘈杂不稳定样例 —— 请在更安静的环境重录，并保持单声部。',
    },
  },
]

const manifestSamples = []
for (const s of SAMPLES) {
  const curve = buildCurve(s.meta.target_frequency_hz, s.cents, s.meta.recording_type === 'scale' ? 0.5 : 0.25)
  const summary = summarize(curve, s.voiced)
  const analysis = {
    sample_id: s.meta.sample_id,
    title: s.meta.title,
    engine: 'librosa.pyin',
    recording_type: s.meta.recording_type,
    target_note: s.meta.target_note_or_scale,
    target_frequency_hz: s.meta.target_frequency_hz,
    duration_sec: s.meta.duration_sec,
    summary,
    pitch_curve: curve,
    feedback: s.feedback,
    source: {
      source_name: s.meta.source_name,
      source_url: s.meta.source_url,
      license: s.meta.license,
      attribution: s.meta.attribution,
      can_show_publicly: s.meta.can_show_publicly,
    },
  }
  writeFileSync(join(ANALYSIS_DIR, `${s.meta.sample_id}.json`), JSON.stringify(analysis, null, 2) + '\n')
  manifestSamples.push({ ...s.meta, analysis: s.meta.sample_id })
}

const manifest = { samples: manifestSamples }
writeFileSync(join(SAMPLES_DIR, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n')

console.log('Wrote:')
console.log('  samples/manifest.json  (' + manifestSamples.length + ' samples)')
for (const s of SAMPLES) {
  console.log(
    `  analysis/${s.meta.sample_id}.json  ` +
      `mean_f0=${summarize(buildCurve(s.meta.target_frequency_hz, s.cents), s.voiced).mean_f0_hz} ` +
      `mean_cents=${summarize(buildCurve(s.meta.target_frequency_hz, s.cents), s.voiced).mean_cents_error} ` +
      `voiced=${s.voiced}`,
  )
}
