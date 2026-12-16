/**
 * performanceLogic.ts 单元测试(node:test + node:assert, 零依赖, 独立可跑)。
 * Unit tests for the pure logic of PerformancePractice / ExamAcademy.
 *
 * Run (from web/):
 *   npx tsc src/lib/performanceLogic.ts --outDir .test-tmp \
 *     --module es2022 --target es2022 --moduleResolution bundler --skipLibCheck \
 *     && node --test tests/performanceLogic.unit.test.mjs
 *
 * performanceLogic.ts is deliberately zero-import, so the compiled bundle is
 * self-contained (same pattern as tests/parser.unit.test.mjs). Evidence tag:
 * unit-test | node v22 | .test-tmp/ is gitignored.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'

import {
  centsDeviation,
  midiToTargetHz,
  median,
  computeNoteDeviationSummary,
  gradeCents,
  buildPracticeWindows,
  alignWindowsToFirstOnset,
  assignFramesToWindows,
  groupFramesByWindow,
  analyzeRecordingLocally,
  aggregateAnalyses,
  computeAbsCentsTrend,
  trimHistory,
  clampSectionScore,
  assertTotalWithinCap,
  bandForTotal,
  PRACTICE_HISTORY_LIMIT,
} from '../.test-tmp/performanceLogic.js'

const ABRSM_THRESHOLDS = { pass: 100, merit: 120, distinction: 130 }

test('centsDeviation follows the 1200*log2 law', () => {
  assert.equal(centsDeviation(440, 440), 0)
  assert.ok(Math.abs(centsDeviation(880, 440) - 1200) < 1e-9)
  assert.ok(Math.abs(centsDeviation(440, 880) + 1200) < 1e-9)
  assert.ok(Math.abs(centsDeviation(445.5, 440) - 21.5) < 0.1)
})

test('centsDeviation rejects non-finite / non-positive input', () => {
  assert.equal(centsDeviation(0, 440), null)
  assert.equal(centsDeviation(-440, 440), null)
  assert.equal(centsDeviation(440, 0), null)
  assert.equal(centsDeviation(NaN, 440), null)
  assert.equal(centsDeviation(Infinity, 440), null)
})

test('midiToTargetHz uses A4=440 equal temperament', () => {
  assert.ok(Math.abs(midiToTargetHz(69) - 440) < 1e-9)
  assert.ok(Math.abs(midiToTargetHz(81) - 880) < 1e-9)
  assert.ok(Math.abs(midiToTargetHz(57) - 220) < 1e-9)
  assert.ok(Math.abs(midiToTargetHz(69, 442) - 442) < 1e-9)
})

test('median handles odd/even/empty', () => {
  assert.equal(median([3, 1, 2]), 2)
  assert.equal(median([4, 1, 2, 3]), 2.5)
  assert.equal(median([]), null)
})

test('computeNoteDeviationSummary: constant offset series', () => {
  const s = computeNoteDeviationSummary(0, [445.5, 445.5, 445.5], 440)
  assert.equal(s.index, 0)
  assert.equal(s.voicedCount, 3)
  assert.ok(Math.abs(s.centerCents - 21.5) < 0.1)
  assert.ok(Math.abs(s.rmsCents - 21.5) < 0.1)
  assert.ok(Math.abs(s.meanAbsCents - 21.5) < 0.1)
})

test('computeNoteDeviationSummary: empty series -> all null', () => {
  const s = computeNoteDeviationSummary(2, [], 440)
  assert.equal(s.voicedCount, 0)
  assert.equal(s.centerCents, null)
  assert.equal(s.rmsCents, null)
  assert.equal(s.meanAbsCents, null)
})

test('gradeCents bands at 15/30 cents', () => {
  assert.equal(gradeCents(5), 'good')
  assert.equal(gradeCents(15), 'good')
  assert.equal(gradeCents(-15), 'good')
  assert.equal(gradeCents(15.1), 'warn')
  assert.equal(gradeCents(-30), 'warn')
  assert.equal(gradeCents(30.1), 'off')
  assert.equal(gradeCents(null), 'none')
})

test('buildPracticeWindows: 1-beat notes at 60 bpm = 1 s each', () => {
  const w = buildPracticeWindows([{ midi: 69 }, { midi: 71 }, { midi: 60 }], 60)
  assert.equal(w.length, 3)
  assert.ok(Math.abs(w[0].startSec - 0) < 1e-9 && Math.abs(w[0].endSec - 1) < 1e-9)
  assert.ok(Math.abs(w[1].startSec - 1) < 1e-9 && Math.abs(w[1].endSec - 2) < 1e-9)
  assert.ok(Math.abs(w[2].targetHz - 261.63) < 0.01) // midi 60 = C4
})

test('buildPracticeWindows: durationBeats + invalid bpm fallback', () => {
  const w = buildPracticeWindows([{ midi: 69, durationBeats: 2 }, { midi: 71 }], 0)
  assert.ok(Math.abs(w[0].endSec - 2) < 1e-9) // 2 beats at fallback 60 bpm
  assert.ok(Math.abs(w[1].startSec - 2) < 1e-9)
  const w2 = buildPracticeWindows([{ midi: 69, durationBeats: NaN }], 60)
  assert.ok(Math.abs(w2[0].endSec - 1) < 1e-9) // NaN duration falls back to 1 beat
})

test('alignWindowsToFirstOnset shifts all windows by (onset - lead)', () => {
  const w = buildPracticeWindows([{ midi: 69 }, { midi: 71 }], 60)
  const shifted = alignWindowsToFirstOnset(w, 1.0, 0.1)
  assert.ok(Math.abs(shifted[0].startSec - 0.9) < 1e-9)
  assert.ok(Math.abs(shifted[0].endSec - 1.9) < 1e-9)
  assert.ok(Math.abs(shifted[1].startSec - 1.9) < 1e-9)
  assert.equal(shifted[0].midi, 69) // identity preserved
  // null onset -> untouched
  const untouched = alignWindowsToFirstOnset(w, null)
  assert.ok(Math.abs(untouched[0].startSec - 0) < 1e-9)
})

test('assignFramesToWindows: half-open membership, -1 outside', () => {
  const w = buildPracticeWindows([{ midi: 69 }, { midi: 71 }, { midi: 73 }], 60)
  const out = assignFramesToWindows([0, 0.5, 1.0, 2.99, 3.0, 9.9], w)
  assert.deepEqual(out, [0, 0, 1, 2, -1, -1])
})

test('groupFramesByWindow splits frames and drops outside frames', () => {
  const w = buildPracticeWindows([{ midi: 69 }, { midi: 71 }], 60)
  const { windows, groups } = groupFramesByWindow(
    [
      { timeSec: 0.9, f0Hz: 442 },
      { timeSec: 1.4, f0Hz: 441 },
      { timeSec: 2.0, f0Hz: 470 }, // second window [1,2) end -> dropped (>= endSec)
      { timeSec: 1.8, f0Hz: 439 },
    ],
    w,
    false, // no onset alignment for this deterministic check
  )
  assert.equal(windows.length, 2)
  assert.equal(groups[0].length, 1) // 0.9 only
  assert.equal(groups[1].length, 2) // 1.4 and 1.8
  assert.deepEqual(groups[1].map((f) => f.f0Hz), [441, 439]) // time-ordered
  // 2.0 fell outside every half-open window -> dropped entirely
})

test('groupFramesByWindow aligns to first onset when requested', () => {
  const w = buildPracticeWindows([{ midi: 69 }, { midi: 71 }], 60)
  const { windows, groups } = groupFramesByWindow(
    [
      { timeSec: 1.0, f0Hz: 440 },
      { timeSec: 1.5, f0Hz: 442 },
      { timeSec: 2.05, f0Hz: 441 },
    ],
    w,
    true,
  )
  // first onset 1.0, lead 0.1 -> shift +0.9: window0 = [0.9, 1.9)
  assert.ok(Math.abs(windows[0].startSec - 0.9) < 1e-9)
  assert.equal(groups[0].length, 2) // 1.0 and 1.5
  assert.equal(groups[1].length, 1) // 2.05 in [1.9, 2.9)
})

test('analyzeRecordingLocally: end-to-end per-note centers', () => {
  const w = buildPracticeWindows([{ midi: 69 }, { midi: 81 }], 60) // A4 then A5, 1 s each
  const frames = [
    { timeSec: 0.2, f0Hz: 445.5 }, // +21.5c vs 440
    { timeSec: 0.5, f0Hz: 434.5 }, // ~ -21.6c
    { timeSec: 1.3, f0Hz: 880 },   // 0c vs 880
  ]
  const summaries = analyzeRecordingLocally(frames, w, true)
  assert.equal(summaries.length, 2)
  assert.equal(summaries[0].voicedCount, 2)
  assert.ok(Math.abs(summaries[0].centerCents) < 0.5) // symmetric +-21.5c
  assert.ok(Math.abs(summaries[0].rmsCents - 21.6) < 0.2)
  assert.equal(summaries[1].voicedCount, 1)
  assert.ok(Math.abs(summaries[1].centerCents) < 1e-6)
  // Symmetric +-21.5c spread: center ~0 ("good"), spread RMS ~21.6c ("warn").
  assert.equal(gradeCents(summaries[0].centerCents), 'good')
  assert.equal(gradeCents(summaries[0].rmsCents), 'warn')
  assert.equal(gradeCents(summaries[1].centerCents), 'good')
})

test('aggregateAnalyses: skips nulls, counts vibrato/glide, means abs centers', () => {
  const mk = (center, rms, vib, glide) => ({
    engine: 'e',
    n_frames: 10,
    n_steady_frames: 10,
    steady_start_sec: 0,
    steady_end_sec: 1,
    cents_series: [],
    steady_cents: [],
    pitch_center_cents: center,
    pitch_center_hz: null,
    cents_rms: rms,
    cents_rms_about_center: null,
    vibrato_detected: vib,
    vibrato_rate_hz: vib ? 5.5 : null,
    vibrato_extent_cents: vib ? 20 : null,
    vibrato_peak_dominance: 0.5,
    glide_detected: glide,
    glide_direction: glide ? 'up' : null,
    glide_net_cents: glide ? 90 : null,
    notes: [],
  })
  const s = aggregateAnalyses([mk(10, 12, true, false), null, mk(-30, 20, false, true)])
  assert.equal(s.notesAnalyzed, 2)
  assert.ok(Math.abs(s.meanAbsCenterCents - 20) < 1e-9) // (10 + 30) / 2
  assert.ok(Math.abs(s.meanRmsCents - 16) < 1e-9) // (12 + 20) / 2
  assert.equal(s.vibratoNotes, 1)
  assert.equal(s.glideNotes, 1)
})

test('computeAbsCentsTrend: improving / regressing / stable / insufficient', () => {
  const imp = computeAbsCentsTrend([30, 28, 26, 20, 18, 12, 10])
  assert.equal(imp.direction, 'improving')
  assert.ok(Math.abs(imp.recentMean - 17.2) < 1e-9)
  assert.ok(Math.abs(imp.overallMean - 144 / 7) < 1e-9)
  assert.ok(imp.deltaAbsCents < -2)

  const reg = computeAbsCentsTrend([10, 12, 14, 18, 20, 24, 26])
  assert.equal(reg.direction, 'regressing')

  const stable = computeAbsCentsTrend([10, 10, 11, 10, 10])
  assert.equal(stable.direction, 'stable')

  assert.equal(computeAbsCentsTrend([10]).direction, 'insufficient')
  assert.equal(computeAbsCentsTrend([null, null]).direction, 'insufficient')
  // nulls are ignored, not treated as zeros
  const withNulls = computeAbsCentsTrend([30, 28, null, 26, 20, 18, 12, 10])
  assert.equal(withNulls.direction, 'improving')
})

test('trimHistory keeps the LAST n entries in order', () => {
  const entries = Array.from({ length: 25 }, (_, i) => ({ i }))
  const trimmed = trimHistory(entries)
  assert.equal(trimmed.length, PRACTICE_HISTORY_LIMIT)
  assert.equal(trimmed[0].i, 5)
  assert.equal(trimmed[19].i, 24)
  assert.equal(trimHistory(entries, 2).length, 2)
})

test('clampSectionScore clamps to [0, max] and rejects garbage', () => {
  assert.equal(clampSectionScore(35, 30), 30)
  assert.equal(clampSectionScore(-5, 30), 0)
  assert.equal(clampSectionScore('25', 30), 25)
  assert.equal(clampSectionScore(25.4, 30), 25)
  assert.equal(clampSectionScore(17.6, 18), 18)
  assert.equal(clampSectionScore('', 30), null)
  assert.equal(clampSectionScore(null, 30), null)
  assert.equal(clampSectionScore(NaN, 30), null)
  assert.equal(clampSectionScore('abc', 30), null)
})

test('assertTotalWithinCap hard gate', () => {
  assert.equal(assertTotalWithinCap(0, 150), true)
  assert.equal(assertTotalWithinCap(150, 150), true)
  assert.equal(assertTotalWithinCap(151, 150), false)
  assert.equal(assertTotalWithinCap(-1, 150), false)
  assert.equal(assertTotalWithinCap(NaN, 150), false)
})

test('bandForTotal: <100 / <120 / <130 gates (examStructure thresholds)', () => {
  assert.equal(bandForTotal(0, ABRSM_THRESHOLDS), 'below_pass')
  assert.equal(bandForTotal(99, ABRSM_THRESHOLDS), 'below_pass')
  assert.equal(bandForTotal(100, ABRSM_THRESHOLDS), 'pass')
  assert.equal(bandForTotal(119, ABRSM_THRESHOLDS), 'pass')
  assert.equal(bandForTotal(120, ABRSM_THRESHOLDS), 'merit')
  assert.equal(bandForTotal(129, ABRSM_THRESHOLDS), 'merit')
  assert.equal(bandForTotal(130, ABRSM_THRESHOLDS), 'distinction')
  assert.equal(bandForTotal(150, ABRSM_THRESHOLDS), 'distinction')
})
