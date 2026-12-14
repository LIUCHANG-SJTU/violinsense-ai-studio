import { midiToNoteName, noteNameToMidi } from './audioEngine'

export type InstrumentKind = 'violin' | 'piano' | 'guitar'
export type ArrangementMode = 'faithful' | 'beginner' | 'performance' | 'ensemble'

export interface ScoreEventTS {
  event_id: string
  kind: 'note' | 'rest'
  measure: number
  onset_beats: number
  duration_beats: number
  voice: number
  midi: number | null
  pitch_name: string | null
  string_index?: number
  fret?: number
  finger?: number
  bowing?: 'up' | 'down'
}

export interface ScorePartTS {
  part_id: string
  name: string
  instrument: InstrumentKind
  clef: 'treble' | 'bass' | 'tab'
  events: ScoreEventTS[]
}

export interface MusicIRDocTS {
  id: string
  title: string
  composer: string
  tempo_bpm: number
  time_signature: { numerator: number; denominator: number }
  key_signature: { fifths: number; mode: 'major' | 'minor' }
  parts: ScorePartTS[]
  license: string
  revisions: Array<{ timestamp: string; summary: string }>
}

function ev(
  idx: number,
  midi: number,
  onset: number,
  dur: number,
  measure: number,
  extra?: Partial<ScoreEventTS>,
): ScoreEventTS {
  return {
    event_id: `ev_${idx}`,
    kind: 'note',
    measure,
    onset_beats: onset,
    duration_beats: dur,
    voice: 1,
    midi,
    pitch_name: midiToNoteName(midi),
    ...extra,
  }
}

export const BUILTIN_SCORES: MusicIRDocTS[] = [
  {
    id: 'a_major_scale_etude',
    title: 'A Major Calibration Scale & Arpeggio',
    composer: 'ViolinSense Lab (CC0)',
    tempo_bpm: 92,
    time_signature: { numerator: 4, denominator: 4 },
    key_signature: { fifths: 3, mode: 'major' },
    license: 'CC0-1.0',
    revisions: [],
    parts: [
      {
        part_id: 'P1',
        name: 'Violin Solo',
        instrument: 'violin',
        clef: 'treble',
        events: [69, 71, 73, 74, 76, 78, 80, 81, 76, 73, 69, 73, 76, 81, 76, 69].map((m, i) =>
          ev(i + 1, m, i, 1, Math.floor(i / 4) + 1, { bowing: i % 2 === 0 ? 'down' : 'up' }),
        ),
      },
    ],
  },
  {
    id: 'twinkle_baroque_var',
    title: 'Twinkle Baroque Variation (Public Domain)',
    composer: 'Traditional / ViolinSense',
    tempo_bpm: 100,
    time_signature: { numerator: 4, denominator: 4 },
    key_signature: { fifths: 3, mode: 'major' },
    license: 'Public Domain',
    revisions: [],
    parts: [
      {
        part_id: 'P1',
        name: 'Violin Lead',
        instrument: 'violin',
        clef: 'treble',
        events: [69, 69, 76, 76, 78, 78, 76, 74, 74, 73, 73, 71, 71, 69].map((m, i) => {
          const isHalf = i === 6 || i === 13
          const onset = i <= 6 ? i : i + 1
          return ev(i + 1, m, onset, isHalf ? 2 : 1, Math.floor(onset / 4) + 1, {
            bowing: i % 2 === 0 ? 'down' : 'up',
          })
        }),
      },
    ],
  },
  {
    id: 'guitar_arpeggio_study',
    title: 'E Minor Fingerboard Position Etude',
    composer: 'ViolinSense Guitar Lab (CC0)',
    tempo_bpm: 88,
    time_signature: { numerator: 4, denominator: 4 },
    key_signature: { fifths: 1, mode: 'minor' },
    license: 'CC0-1.0',
    revisions: [],
    parts: [
      {
        part_id: 'P1',
        name: 'Classical Guitar',
        instrument: 'guitar',
        clef: 'tab',
        events: [52, 59, 64, 67, 71, 67, 64, 59, 55, 62, 67, 71, 74, 71, 67, 62].map((m, i) =>
          ev(i + 1, m, i * 0.5, 0.5, Math.floor((i * 0.5) / 4) + 1),
        ),
      },
    ],
  },
  {
    id: 'damaged_omr_study',
    title: 'Damaged OMR Sample (Underflow & Octave Error)',
    composer: 'ViolinSense-Restore Benchmark',
    tempo_bpm: 84,
    time_signature: { numerator: 4, denominator: 4 },
    key_signature: { fifths: 0, mode: 'major' },
    license: 'CC0-1.0',
    revisions: [],
    parts: [
      {
        part_id: 'P1',
        name: 'Violin (Damaged OMR)',
        instrument: 'violin',
        clef: 'treble',
        events: [
          // Measure 1: only 3 beats (missing 1 beat) + low E2 (MIDI 40) octave error
          ev(1, 40, 0, 1, 1),
          ev(2, 69, 1, 1, 1),
          ev(3, 71, 2, 1, 1),
          // Measure 2: clean 4 beats
          ev(4, 72, 4, 1, 2),
          ev(5, 74, 5, 1, 2),
          ev(6, 76, 6, 1, 2),
          ev(7, 72, 7, 1, 2),
        ],
      },
    ],
  },
]

// --- 1. Guitar Viterbi DP vs Greedy Fingering Optimizer (Tunings + Capo + Chord Diagrams) ---
export const GUITAR_TUNINGS: Record<string, { label: string; openMidis: number[] }> = {
  standard: { label: 'Standard (E A D G B E)', openMidis: [64, 59, 55, 50, 45, 40] },
  drop_d: { label: 'Drop D (D A D G B E)', openMidis: [64, 59, 55, 50, 45, 38] },
  dadgad: { label: 'DADGAD (D A D G A D)', openMidis: [62, 57, 55, 50, 45, 38] },
  open_g: { label: 'Open G (D G D G B D)', openMidis: [62, 59, 55, 50, 43, 38] },
}

export const GUITAR_TUNING = GUITAR_TUNINGS.standard.openMidis // Strings 1..6 (E4 down to E2)

export interface GuitarChordDiagram {
  name: string
  frets: Array<number | 'x'> // String 6 (low E) -> String 1 (high E)
  fingers: Array<number | null>
  midis: number[]
}

export const GUITAR_CHORDS: GuitarChordDiagram[] = [
  { name: 'C Major', frets: ['x', 3, 2, 0, 1, 0], fingers: [null, 3, 2, null, 1, null], midis: [48, 52, 55, 60, 64] },
  { name: 'G Major', frets: [3, 2, 0, 0, 0, 3], fingers: [2, 1, null, null, null, 3], midis: [43, 47, 50, 55, 59, 67] },
  { name: 'D Major', frets: ['x', 'x', 0, 2, 3, 2], fingers: [null, null, null, 1, 3, 2], midis: [50, 57, 62, 66] },
  { name: 'E Minor', frets: [0, 2, 2, 0, 0, 0], fingers: [null, 2, 3, null, null, null], midis: [40, 47, 52, 55, 59, 64] },
  { name: 'A Minor', frets: ['x', 0, 2, 2, 1, 0], fingers: [null, null, 2, 3, 1, null], midis: [45, 52, 57, 60, 64] },
  { name: 'A7', frets: ['x', 0, 2, 0, 2, 0], fingers: [null, null, 2, null, 3, null], midis: [45, 52, 55, 61, 64] },
]

export interface FretPosTS {
  string: number // 1..6
  fret: number // -1 if infeasible
  finger: number
  playable?: boolean
}

export interface FingeringResultTS {
  positions: FretPosTS[]
  total_cost: number
  total_hand_shift: number
  playability_score: number
  infeasible_indices: number[]
}

export function candidatePositionsTS(
  midi: number,
  maxFret = 19,
  tuningKey = 'standard',
  capo = 0,
): FretPosTS[] {
  const base = GUITAR_TUNINGS[tuningKey]?.openMidis ?? GUITAR_TUNING
  const effMax = Math.max(1, maxFret - Math.max(0, capo))
  const out: FretPosTS[] = []
  for (let i = 0; i < base.length; i++) {
    const fret = midi - (base[i] + capo)
    if (fret >= 0 && fret <= effMax) {
      out.push({
        string: i + 1,
        fret,
        finger: fret === 0 ? 0 : ((fret - 1) % 4) + 1,
        playable: true,
      })
    }
  }
  return out
}

function unaryCost(p: FretPosTS): number {
  if (p.playable === false) return 25
  return p.fret === 0 ? 0.1 : 0.35 * p.fret + (p.fret > 12 ? 1.8 : 0)
}

function transitionCost(a: FretPosTS, b: FretPosTS): number {
  if (a.playable === false || b.playable === false) return 10
  const fretJump = a.fret === 0 || b.fret === 0 ? 0.4 : Math.abs(b.fret - a.fret) * 1.15
  const stringJump = Math.abs(b.string - a.string) * 0.65
  const stretchPenalty = a.fret > 0 && b.fret > 0 && Math.abs(b.fret - a.fret) > 4 ? 4.0 : 0
  return fretJump + stringJump + stretchPenalty
}

export function optimizeGuitarFingeringTS(
  midis: number[],
  maxFret = 19,
  tuningKey = 'standard',
  capo = 0,
): FingeringResultTS {
  if (!midis.length) {
    return { positions: [], total_cost: 0, total_hand_shift: 0, playability_score: 100, infeasible_indices: [] }
  }
  const infeasible: number[] = []
  const layers = midis.map((m, idx) => {
    const cands = candidatePositionsTS(m, maxFret, tuningKey, capo)
    if (!cands.length) {
      infeasible.push(idx)
      return [{ string: 1, fret: -1, finger: 0, playable: false }]
    }
    return cands
  })
  const dp: number[][] = [layers[0].map(unaryCost)]
  const back: number[][] = [layers[0].map(() => -1)]

  for (let t = 1; t < layers.length; t++) {
    const curCost: number[] = []
    const curBack: number[] = []
    for (let j = 0; j < layers[t].length; j++) {
      let best = Infinity
      let bestPrev = 0
      for (let i = 0; i < layers[t - 1].length; i++) {
        const c = dp[t - 1][i] + transitionCost(layers[t - 1][i], layers[t][j]) + unaryCost(layers[t][j])
        if (c < best) {
          best = c
          bestPrev = i
        }
      }
      curCost.push(best)
      curBack.push(bestPrev)
    }
    dp.push(curCost)
    back.push(curBack)
  }

  let lastIdx = 0
  let bestFinal = Infinity
  for (let j = 0; j < dp[dp.length - 1].length; j++) {
    if (dp[dp.length - 1][j] < bestFinal) {
      bestFinal = dp[dp.length - 1][j]
      lastIdx = j
    }
  }

  const path: FretPosTS[] = new Array(layers.length)
  let cur = lastIdx
  for (let t = layers.length - 1; t >= 0; t--) {
    path[t] = layers[t][cur]
    cur = back[t][cur]
  }

  let shift = 0
  for (let t = 1; t < path.length; t++) {
    if (path[t].playable !== false && path[t - 1].playable !== false && path[t].fret > 0 && path[t - 1].fret > 0) {
      shift += Math.abs(path[t].fret - path[t - 1].fret)
    }
  }
  const avgCost = bestFinal / Math.max(1, midis.length)
  const score = Math.max(0, Math.min(100, Number((100 - avgCost * 5 - infeasible.length * 18).toFixed(1))))
  return {
    positions: path,
    total_cost: Number(bestFinal.toFixed(2)),
    total_hand_shift: shift,
    playability_score: score,
    infeasible_indices: infeasible,
  }
}

export function greedyGuitarFingeringTS(
  midis: number[],
  maxFret = 19,
  tuningKey = 'standard',
  capo = 0,
): FingeringResultTS {
  if (!midis.length) {
    return { positions: [], total_cost: 0, total_hand_shift: 0, playability_score: 100, infeasible_indices: [] }
  }
  const positions: FretPosTS[] = []
  const infeasible: number[] = []
  let cost = 0
  let shift = 0
  for (let t = 0; t < midis.length; t++) {
    const cands = candidatePositionsTS(midis[t], maxFret, tuningKey, capo)
    let chosen: FretPosTS
    if (!cands.length) {
      infeasible.push(t)
      chosen = { string: 1, fret: -1, finger: 0, playable: false }
    } else {
      cands.sort((a, b) => a.fret - b.fret || a.string - b.string)
      chosen = cands[0]
    }
    cost += unaryCost(chosen)
    if (t > 0) {
      cost += transitionCost(positions[t - 1], chosen)
      if (chosen.playable !== false && positions[t - 1].playable !== false && chosen.fret > 0 && positions[t - 1].fret > 0) {
        shift += Math.abs(chosen.fret - positions[t - 1].fret)
      }
    }
    positions.push(chosen)
  }
  const avgCost = cost / Math.max(1, midis.length)
  const score = Math.max(0, Math.min(100, Number((100 - avgCost * 5 - infeasible.length * 18).toFixed(1))))
  return {
    positions,
    total_cost: Number(cost.toFixed(2)),
    total_hand_shift: shift,
    playability_score: score,
    infeasible_indices: infeasible,
  }
}

// --- 2. Cross-Instrument Playability Arrangement ---
const RANGES: Record<InstrumentKind, { lo: number; hi: number; clef: 'treble' | 'bass' | 'tab' }> = {
  violin: { lo: 55, hi: 93, clef: 'treble' },
  piano: { lo: 21, hi: 108, clef: 'treble' },
  guitar: { lo: 40, hi: 83, clef: 'tab' },
}

export interface ArrangementReportTS {
  target_instrument: InstrumentKind
  mode: ArrangementMode
  transposed_notes: number
  playability_score: number
  note_en: string
  note_zh: string
}

export function arrangeScoreTS(
  doc: MusicIRDocTS,
  target: InstrumentKind,
  mode: ArrangementMode,
): { arranged: MusicIRDocTS; report: ArrangementReportTS } {
  const { lo, hi, clef } = RANGES[target]
  const srcNotes = doc.parts.flatMap((p) => p.events.filter((e) => e.kind === 'note' && e.midi !== null))
  let transposed = 0

  const arrangedEvents: ScoreEventTS[] = srcNotes.map((e, i) => {
    let m = e.midi ?? 69
    let changed = false
    while (m < lo) {
      m += 12
      changed = true
    }
    while (m > hi) {
      m -= 12
      changed = true
    }
    if (changed) transposed++
    const dur = mode === 'beginner' && e.duration_beats < 0.5 ? 0.5 : e.duration_beats
    return {
      ...e,
      event_id: `arr_${i + 1}`,
      midi: m,
      pitch_name: midiToNoteName(m),
      duration_beats: dur,
      bowing: target === 'violin' ? (i % 2 === 0 ? 'down' : 'up') : undefined,
      string_index: undefined,
      fret: undefined,
      finger: undefined,
    }
  })

  if (target === 'guitar' && arrangedEvents.length) {
    const fing = optimizeGuitarFingeringTS(arrangedEvents.map((e) => e.midi ?? 64))
    arrangedEvents.forEach((e, idx) => {
      e.string_index = fing.positions[idx].string
      e.fret = fing.positions[idx].fret
      e.finger = fing.positions[idx].finger
    })
  }

  const score = Math.max(48, Math.min(100, Number((100 - (transposed / Math.max(1, arrangedEvents.length)) * 22).toFixed(1))))
  const arranged: MusicIRDocTS = {
    ...doc,
    id: `${doc.id}_${target}_${mode}`,
    parts: [
      {
        part_id: 'P1',
        name: `${target[0].toUpperCase()}${target.slice(1)} (${mode})`,
        instrument: target,
        clef,
        events: arrangedEvents,
      },
    ],
    revisions: [
      ...doc.revisions,
      { timestamp: new Date().toLocaleTimeString(), summary: `Arranged for ${target} (${mode})` },
    ],
  }

  return {
    arranged,
    report: {
      target_instrument: target,
      mode,
      transposed_notes: transposed,
      playability_score: score,
      note_en: `Folded ${transposed} out-of-range note(s) into ${target} physical compass (${midiToNoteName(lo)}–${midiToNoteName(hi)}).`,
      note_zh: `已将 ${transposed} 个超音域音符折叠至 ${target} 物理可演奏音域（${midiToNoteName(lo)}–${midiToNoteName(hi)}）。`,
    },
  }
}

// --- 3. Undoable Score Restoration Auditor ---
export interface RepairCandidateTS {
  candidate_id: string
  issue_type: 'measure_underflow' | 'out_of_range_pitch'
  measure: number
  confidence: number
  description_en: string
  description_zh: string
  op: 'insert_rest' | 'fix_pitch'
  payload: { duration_beats?: number; event_id?: string; new_midi?: number }
}

export function detectRepairCandidatesTS(doc: MusicIRDocTS): RepairCandidateTS[] {
  const expected = doc.time_signature.numerator * (4 / doc.time_signature.denominator)
  const out: RepairCandidateTS[] = []
  const part = doc.parts[0]
  if (!part) return out
  const { lo, hi } = RANGES[part.instrument]

  const byMeasure = new Map<number, ScoreEventTS[]>()
  for (const e of part.events) {
    const arr = byMeasure.get(e.measure) ?? []
    arr.push(e)
    byMeasure.set(e.measure, arr)
  }

  let cid = 0
  for (const [m, evs] of [...byMeasure.entries()].sort((a, b) => a[0] - b[0])) {
    const sum = Number(evs.reduce((acc, e) => acc + e.duration_beats, 0).toFixed(3))
    const diff = Number((expected - sum).toFixed(3))
    if (diff > 0.05) {
      cid++
      out.push({
        candidate_id: `rep_${cid}_rest`,
        issue_type: 'measure_underflow',
        measure: m,
        confidence: 0.88,
        description_en: `Measure ${m} has ${sum}/${expected} beats — insert a ${diff}-beat rest.`,
        description_zh: `第 ${m} 小节仅有 ${sum}/${expected} 拍 —— 建议补齐 ${diff} 拍休止符。`,
        op: 'insert_rest',
        payload: { duration_beats: diff },
      })
    }
    for (const e of evs) {
      if (e.kind === 'note' && e.midi !== null && (e.midi < lo || e.midi > hi)) {
        let fixed = e.midi
        while (fixed < lo) fixed += 12
        while (fixed > hi) fixed -= 12
        cid++
        out.push({
          candidate_id: `rep_${cid}_oct`,
          issue_type: 'out_of_range_pitch',
          measure: m,
          confidence: 0.93,
          description_en: `Note ${e.pitch_name} in M${m} is outside ${part.instrument} range — octave-fix to ${midiToNoteName(fixed)}.`,
          description_zh: `第 ${m} 小节 ${e.pitch_name} 超出 ${part.instrument} 音域 —— 建议八度修正为 ${midiToNoteName(fixed)}。`,
          op: 'fix_pitch',
          payload: { event_id: e.event_id, new_midi: fixed },
        })
      }
    }
  }
  return out
}

export function applyRepairTS(doc: MusicIRDocTS, cand: RepairCandidateTS): MusicIRDocTS {
  const part = doc.parts[0]
  if (!part) return doc
  let nextEvents = part.events.map((e) => ({ ...e }))
  if (cand.op === 'insert_rest') {
    const mEvs = nextEvents.filter((e) => e.measure === cand.measure)
    const maxEnd = mEvs.reduce((mx, e) => Math.max(mx, e.onset_beats + e.duration_beats), (cand.measure - 1) * 4)
    nextEvents.push({
      event_id: `rest_${Date.now().toString(36)}`,
      kind: 'rest',
      measure: cand.measure,
      onset_beats: maxEnd,
      duration_beats: cand.payload.duration_beats ?? 1,
      voice: 1,
      midi: null,
      pitch_name: null,
    })
    nextEvents.sort((a, b) => a.measure - b.measure || a.onset_beats - b.onset_beats)
  } else if (cand.op === 'fix_pitch' && cand.payload.event_id && cand.payload.new_midi !== undefined) {
    const fixedMidi = cand.payload.new_midi
    nextEvents = nextEvents.map((e) =>
      e.event_id === cand.payload.event_id
        ? { ...e, midi: fixedMidi, pitch_name: midiToNoteName(fixedMidi) }
        : e,
    )
  }
  return {
    ...doc,
    parts: [{ ...part, events: nextEvents }],
    revisions: [
      ...doc.revisions,
      { timestamp: new Date().toLocaleTimeString(), summary: cand.description_en },
    ],
  }
}

// --- 4. Causal Online Score Follower (TypeScript mirror of ViolinSense-Align) ---
export type FollowerStateTS =
  | 'tracking'
  | 'paused'
  | 'wrong_note'
  | 'safety_pause'
  | 'recovered'
  | 'finished'

export interface AlignmentStepTS {
  obs_time_sec: number
  obs_midi: number | null
  score_index: number
  score_beats: number
  beat_phase: number
  uncertainty: number
  tempo_ratio: number
  adapted_bpm: number
  state: FollowerStateTS
  chord_midis: number[]
  note_en: string
  note_zh: string
}

export class CausalFollowerTS {
  private targets: ScoreEventTS[]
  private nominalBpm: number
  private safetyPauseWrongLimit: number
  public cursor = 0
  public tempoRatio = 1.0
  private lastMatchTime: number | null = null
  private consecutiveWrong = 0

  constructor(events: ScoreEventTS[], nominalBpm = 96, safetyPauseWrongLimit = 3) {
    this.targets = events.filter((e) => e.kind === 'note' && e.midi !== null)
    this.nominalBpm = Math.max(30, nominalBpm)
    this.safetyPauseWrongLimit = Math.max(2, safetyPauseWrongLimit)
  }

  public reset(): void {
    this.cursor = 0
    this.tempoRatio = 1.0
    this.lastMatchTime = null
    this.consecutiveWrong = 0
  }

  public step(obsTimeSec: number, obsMidi: number | null): AlignmentStepTS {
    const chordForBeat = (beats: number): number[] => {
      const bar = Math.floor(beats / 4) % 4
      const offsets = [0, 5, 7, 0]
      const root = 57 + offsets[bar] // A major/diatonic anchor
      return [root, root + 4, root + 7]
    }

    const beatPhaseOf = (beats: number) => Number((((beats % 4) + 4) % 4 / 4).toFixed(3))

    if (!this.targets.length || this.cursor >= this.targets.length) {
      const last = this.targets[Math.max(0, this.targets.length - 1)]
      return {
        obs_time_sec: obsTimeSec,
        obs_midi: obsMidi,
        score_index: Math.max(0, this.targets.length - 1),
        score_beats: last?.onset_beats ?? 0,
        beat_phase: 1,
        uncertainty: 0,
        tempo_ratio: this.tempoRatio,
        adapted_bpm: Math.round(this.nominalBpm * this.tempoRatio),
        state: 'finished',
        chord_midis: [],
        note_en: 'Phrase completed.',
        note_zh: '乐句演奏完成。',
      }
    }

    if (obsMidi === null) {
      const cur = this.targets[this.cursor]
      return {
        obs_time_sec: obsTimeSec,
        obs_midi: null,
        score_index: this.cursor,
        score_beats: cur.onset_beats,
        beat_phase: beatPhaseOf(cur.onset_beats),
        uncertainty: Number(Math.min(1, 0.35 + this.consecutiveWrong * 0.2).toFixed(2)),
        tempo_ratio: this.tempoRatio,
        adapted_bpm: Math.round(this.nominalBpm * this.tempoRatio),
        state: 'paused',
        chord_midis: [],
        note_en: 'Player paused — accompaniment waiting on current beat.',
        note_zh: '检测到停顿——钢琴伴奏已在当前拍点自动等待。',
      }
    }

    let bestIdx = -1
    let bestCost = Infinity
    const hi = Math.min(this.targets.length, this.cursor + 5)
    for (let idx = this.cursor; idx < hi; idx++) {
      const tMidi = this.targets[idx].midi ?? 69
      const err = Math.abs(tMidi - obsMidi)
      const jump = idx - this.cursor
      if (err === 0) {
        const c = 0.25 * jump
        if (c < bestCost) {
          bestCost = c
          bestIdx = idx
        }
      } else if (err === 12) {
        const c = 1.5 + 0.5 * jump
        if (c < bestCost) {
          bestCost = c
          bestIdx = idx
        }
      }
    }

    let recovered = false
    if (bestIdx < 0 && this.consecutiveWrong >= 1) {
      const lo = Math.max(0, this.cursor - 3)
      for (let idx = lo; idx < this.cursor; idx++) {
        if (this.targets[idx].midi === obsMidi) {
          bestIdx = idx
          recovered = true
          break
        }
      }
    }

    if (bestIdx < 0) {
      this.consecutiveWrong++
      const cur = this.targets[this.cursor]
      const chord = chordForBeat(cur.onset_beats)
      const uncertainty = Number(Math.min(1, 0.3 + this.consecutiveWrong * 0.25).toFixed(2))
      const isSafetyPause = this.consecutiveWrong >= this.safetyPauseWrongLimit
      return {
        obs_time_sec: obsTimeSec,
        obs_midi: obsMidi,
        score_index: this.cursor,
        score_beats: cur.onset_beats,
        beat_phase: beatPhaseOf(cur.onset_beats),
        uncertainty,
        tempo_ratio: this.tempoRatio,
        adapted_bpm: Math.round(this.nominalBpm * this.tempoRatio),
        state: isSafetyPause ? 'safety_pause' : 'wrong_note',
        chord_midis: isSafetyPause ? [] : [chord[0]],
        note_en: isSafetyPause
          ? `High uncertainty (${Math.round(uncertainty * 100)}%) — Safety Pause active. Play ${cur.pitch_name} to re-lock.`
          : `Wrong note (${midiToNoteName(obsMidi)}) — softened bass anchor, awaiting ${cur.pitch_name}.`,
        note_zh: isSafetyPause
          ? `高不确定度（${Math.round(uncertainty * 100)}%）——已触发安全暂停。请演奏 ${cur.pitch_name} 重新锁拍。`
          : `检测到错音（${midiToNoteName(obsMidi)}）——已降低伴奏力度并等待目标音 ${cur.pitch_name}。`,
      }
    }

    if (this.lastMatchTime !== null && bestIdx > this.cursor) {
      const dt = Math.max(0.08, obsTimeSec - this.lastMatchTime)
      const dBeats = Math.max(0.25, this.targets[bestIdx].onset_beats - this.targets[this.cursor].onset_beats)
      const expectedDt = dBeats * (60 / this.nominalBpm)
      const ratio = Math.max(0.5, Math.min(1.8, expectedDt / dt))
      this.tempoRatio = Number((0.7 * this.tempoRatio + 0.3 * ratio).toFixed(2))
    }

    const reportIdx = bestIdx
    const matched = this.targets[reportIdx]
    const jumped = Math.abs(reportIdx - this.cursor)
    this.cursor = Math.min(this.targets.length - 1, reportIdx + 1)
    this.lastMatchTime = obsTimeSec
    this.consecutiveWrong = 0
    const adaptedBpm = Math.round(this.nominalBpm * this.tempoRatio)
    const uncertainty = Number(Math.min(0.45, 0.08 + jumped * 0.08).toFixed(2))

    return {
      obs_time_sec: obsTimeSec,
      obs_midi: obsMidi,
      score_index: reportIdx,
      score_beats: matched.onset_beats,
      beat_phase: beatPhaseOf(matched.onset_beats),
      uncertainty,
      tempo_ratio: this.tempoRatio,
      adapted_bpm: adaptedBpm,
      state: recovered ? 'recovered' : 'tracking',
      chord_midis: chordForBeat(matched.onset_beats),
      note_en: recovered
        ? `Re-synchronized at ${matched.pitch_name} (${adaptedBpm} BPM).`
        : `Locked onto ${matched.pitch_name} · ${adaptedBpm} BPM.`,
      note_zh: recovered
        ? `已在 ${matched.pitch_name} 重新对齐（${adaptedBpm} BPM）。`
        : `精准跟踪 ${matched.pitch_name} · ${adaptedBpm} BPM。`,
    }
  }
}

// --- 5. Real MusicXML & Binary Standard MIDI File (.mid) Export ---
export function musicirToMusicXML(doc: MusicIRDocTS): string {
  const part = doc.parts[0]
  const divisions = 4
  const byMeasure = new Map<number, ScoreEventTS[]>()
  for (const e of part?.events ?? []) {
    const arr = byMeasure.get(e.measure) ?? []
    arr.push(e)
    byMeasure.set(e.measure, arr)
  }
  const measuresXml = [...byMeasure.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([mNum, evs], idx) => {
      const attrs =
        idx === 0
          ? `<attributes><divisions>${divisions}</divisions><key><fifths>${doc.key_signature.fifths}</fifths></key><time><beats>${doc.time_signature.numerator}</beats><beat-type>${doc.time_signature.denominator}</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>`
          : ''
      const notes = evs
        .map((e) => {
          const dur = Math.max(1, Math.round(e.duration_beats * divisions))
          if (e.kind === 'rest' || e.midi === null) {
            return `<note><rest/><duration>${dur}</duration></note>`
          }
          const name = midiToNoteName(e.midi)
          const step = name[0]
          const alter = name.includes('#') ? '<alter>1</alter>' : ''
          const octave = name.slice(name.includes('#') ? 2 : 1)
          return `<note><pitch><step>${step}</step>${alter}<octave>${octave}</octave></pitch><duration>${dur}</duration></note>`
        })
        .join('')
      return `    <measure number="${mNum}">${attrs}${notes}</measure>`
    })
    .join('\n')

  return `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>${doc.title.replace(/&/g, '&amp;').replace(/</g, '&lt;')}</work-title></work>
  <part-list><score-part id="P1"><part-name>${part?.name ?? 'Part 1'}</part-name></score-part></part-list>
  <part id="P1">
${measuresXml}
  </part>
</score-partwise>
`
}

export function musicxmlToMusicIR(xmlText: string, fallbackTitle = 'Imported MusicXML'): MusicIRDocTS {
  const parser = new DOMParser()
  const xml = parser.parseFromString(xmlText, 'application/xml')
  const title = xml.querySelector('work-title')?.textContent?.trim() || fallbackTitle
  const divisions = Math.max(1, parseInt(xml.querySelector('divisions')?.textContent || '4', 10) || 4)
  const beats = parseInt(xml.querySelector('time > beats')?.textContent || '4', 10) || 4
  const beatType = parseInt(xml.querySelector('time > beat-type')?.textContent || '4', 10) || 4
  const fifths = parseInt(xml.querySelector('key > fifths')?.textContent || '0', 10) || 0

  const events: ScoreEventTS[] = []
  let cursorBeats = 0
  let idx = 0
  xml.querySelectorAll('part measure').forEach((mEl, mIdx) => {
    const mNum = parseInt(mEl.getAttribute('number') || String(mIdx + 1), 10) || mIdx + 1
    mEl.querySelectorAll('note').forEach((nEl) => {
      const durDiv = parseInt(nEl.querySelector('duration')?.textContent || String(divisions), 10) || divisions
      const durBeats = Number((durDiv / divisions).toFixed(3))
      const isRest = Boolean(nEl.querySelector('rest'))
      idx++
      if (isRest) {
        events.push({
          event_id: `imp_${idx}`,
          kind: 'rest',
          measure: mNum,
          onset_beats: Number(cursorBeats.toFixed(3)),
          duration_beats: durBeats,
          voice: 1,
          midi: null,
          pitch_name: null,
        })
      } else {
        const step = nEl.querySelector('pitch > step')?.textContent?.trim() || 'A'
        const alter = parseInt(nEl.querySelector('pitch > alter')?.textContent || '0', 10) || 0
        const octave = parseInt(nEl.querySelector('pitch > octave')?.textContent || '4', 10) || 4
        const alterStr = alter > 0 ? '#' : alter < 0 ? 'b' : ''
        const midi = noteNameToMidi(`${step}${alterStr}${octave}`)
        events.push(ev(idx, midi, Number(cursorBeats.toFixed(3)), durBeats, mNum))
      }
      cursorBeats += durBeats
    })
  })

  return {
    id: `xml_${Date.now().toString(36)}`,
    title,
    composer: 'Imported MusicXML',
    tempo_bpm: 96,
    time_signature: { numerator: beats, denominator: beatType },
    key_signature: { fifths, mode: 'major' },
    license: 'User Imported',
    revisions: [{ timestamp: new Date().toLocaleTimeString(), summary: 'Imported MusicXML file' }],
    parts: [
      {
        part_id: 'P1',
        name: 'Imported Part',
        instrument: 'violin',
        clef: 'treble',
        events: events.length ? events : BUILTIN_SCORES[0].parts[0].events,
      },
    ],
  }
}

function encodeVlq(val: number): number[] {
  let v = Math.max(0, Math.floor(val))
  const bytes = [v & 0x7f]
  v >>= 7
  while (v > 0) {
    bytes.unshift((v & 0x7f) | 0x80)
    v >>= 7
  }
  return bytes
}

export function musicirToMidiBytes(doc: MusicIRDocTS): Uint8Array {
  const ppq = 480
  const mpq = Math.round(60_000_000 / Math.max(30, doc.tempo_bpm))
  const rawEvents: Array<{ tick: number; bytes: number[] }> = [
    { tick: 0, bytes: [0xff, 0x51, 0x03, (mpq >> 16) & 0xff, (mpq >> 8) & 0xff, mpq & 0xff] },
  ]
  const part = doc.parts[0]
  for (const e of part?.events ?? []) {
    if (e.kind === 'note' && e.midi !== null) {
      const start = Math.round(e.onset_beats * ppq)
      const end = Math.round((e.onset_beats + e.duration_beats) * ppq)
      rawEvents.push({ tick: start, bytes: [0x90, e.midi & 0x7f, 88] })
      rawEvents.push({ tick: end, bytes: [0x80, e.midi & 0x7f, 0] })
    }
  }
  rawEvents.sort((a, b) => a.tick - b.tick)

  const trackData: number[] = []
  let prev = 0
  for (const evItem of rawEvents) {
    trackData.push(...encodeVlq(evItem.tick - prev), ...evItem.bytes)
    prev = evItem.tick
  }
  trackData.push(0x00, 0xff, 0x2f, 0x00)

  const len = trackData.length
  const out = [
    // MThd
    0x4d, 0x54, 0x68, 0x64, 0x00, 0x00, 0x00, 0x06, 0x00, 0x00, 0x00, 0x01, (ppq >> 8) & 0xff, ppq & 0xff,
    // MTrk
    0x4d, 0x54, 0x72, 0x6b, (len >> 24) & 0xff, (len >> 16) & 0xff, (len >> 8) & 0xff, len & 0xff,
    ...trackData,
  ]
  return new Uint8Array(out)
}

export function midiBytesToMusicIR(bytes: Uint8Array, fallbackTitle = 'Imported MIDI'): MusicIRDocTS {
  // Minimal Standard MIDI File (SMF Format 0/1) parser for browser Score Studio import
  let pos = 0
  const readU16 = () => {
    const v = ((bytes[pos] ?? 0) << 8) | (bytes[pos + 1] ?? 0)
    pos += 2
    return v
  }
  const readU32 = () => {
    const v =
      (((bytes[pos] ?? 0) << 24) >>> 0) |
      ((bytes[pos + 1] ?? 0) << 16) |
      ((bytes[pos + 2] ?? 0) << 8) |
      (bytes[pos + 3] ?? 0)
    pos += 4
    return v
  }
  const readVlq = () => {
    let val = 0
    while (pos < bytes.length) {
      const b = bytes[pos++]
      val = (val << 7) | (b & 0x7f)
      if ((b & 0x80) === 0) break
    }
    return val
  }

  let ppq = 480
  let tempoBpm = 96
  const activeNotes = new Map<number, number>()
  const parsed: Array<{ midi: number; startBeat: number; durBeat: number }> = []

  if (bytes.length >= 14 && bytes[0] === 0x4d && bytes[1] === 0x54 && bytes[2] === 0x68 && bytes[3] === 0x64) {
    pos = 4
    const hdrLen = readU32()
    readU16() // format
    const numTracks = readU16()
    ppq = Math.max(1, readU16() & 0x7fff)
    pos = 8 + hdrLen

    for (let tr = 0; tr < numTracks && pos + 8 <= bytes.length; tr++) {
      const isMTrk =
        bytes[pos] === 0x4d && bytes[pos + 1] === 0x54 && bytes[pos + 2] === 0x72 && bytes[pos + 3] === 0x6b
      pos += 4
      const trLen = readU32()
      const trEnd = Math.min(bytes.length, pos + trLen)
      if (!isMTrk) {
        pos = trEnd
        continue
      }
      let tick = 0
      let runningStatus = 0
      while (pos < trEnd) {
        tick += readVlq()
        if (pos >= trEnd) break
        let status = bytes[pos]
        if (status < 0x80) {
          status = runningStatus
        } else {
          pos++
          if (status < 0xf0) runningStatus = status
        }
        const type = status & 0xf0
        if (type === 0x90) {
          const note = bytes[pos++] ?? 69
          const vel = bytes[pos++] ?? 0
          if (vel > 0) {
            activeNotes.set(note, tick)
          } else if (activeNotes.has(note)) {
            const st = activeNotes.get(note)!
            activeNotes.delete(note)
            parsed.push({
              midi: note,
              startBeat: Number((st / ppq).toFixed(3)),
              durBeat: Math.max(0.25, Number(((tick - st) / ppq).toFixed(3))),
            })
          }
        } else if (type === 0x80) {
          const note = bytes[pos++] ?? 69
          pos++ // velocity
          if (activeNotes.has(note)) {
            const st = activeNotes.get(note)!
            activeNotes.delete(note)
            parsed.push({
              midi: note,
              startBeat: Number((st / ppq).toFixed(3)),
              durBeat: Math.max(0.25, Number(((tick - st) / ppq).toFixed(3))),
            })
          }
        } else if (type === 0xa0 || type === 0xb0 || type === 0xe0) {
          pos += 2
        } else if (type === 0xc0 || type === 0xd0) {
          pos += 1
        } else if (status === 0xff) {
          const metaType = bytes[pos++] ?? 0
          const len = readVlq()
          if (metaType === 0x51 && len === 3 && pos + 2 < trEnd) {
            const mpq = (bytes[pos] << 16) | (bytes[pos + 1] << 8) | bytes[pos + 2]
            if (mpq > 0) tempoBpm = Math.round(60_000_000 / mpq)
          }
          pos += len
        } else if (status === 0xf0 || status === 0xf7) {
          const len = readVlq()
          pos += len
        } else {
          break
        }
      }
      pos = trEnd
    }
  }

  parsed.sort((a, b) => a.startBeat - b.startBeat || a.midi - b.midi)
  const events: ScoreEventTS[] = parsed.slice(0, 256).map((n, i) =>
    ev(i + 1, n.midi, n.startBeat, n.durBeat, Math.floor(n.startBeat / 4) + 1),
  )

  return {
    id: `mid_${Date.now().toString(36)}`,
    title: fallbackTitle,
    composer: 'Imported Standard MIDI (.mid)',
    tempo_bpm: Math.max(40, Math.min(220, tempoBpm)),
    time_signature: { numerator: 4, denominator: 4 },
    key_signature: { fifths: 0, mode: 'major' },
    license: 'User Imported',
    revisions: [{ timestamp: new Date().toLocaleTimeString(), summary: `Imported MIDI (${events.length} notes)` }],
    parts: [
      {
        part_id: 'P1',
        name: 'MIDI Track 1',
        instrument: 'piano',
        clef: 'treble',
        events: events.length ? events : BUILTIN_SCORES[0].parts[0].events,
      },
    ],
  }
}

export function triggerFileDownload(filename: string, content: string | Uint8Array, mime: string): void {
  const blob =
    typeof content === 'string'
      ? new Blob([content], { type: mime })
      : new Blob([new Uint8Array(content)], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}
