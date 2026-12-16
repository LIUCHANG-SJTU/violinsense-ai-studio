/**
 * PerformancePractice + ExamAcademy pure logic (V1.0 Workflow I).
 * Scope: NEW file only — reuses examStructure/examScoring/audioEngine at the
 * page layer; this module itself is deliberately ZERO-IMPORT so it can be
 * compiled standalone (`tsc src/lib/performanceLogic.ts --outDir .test-tmp
 * --module es2022 --target es2022 --moduleResolution bundler --skipLibCheck`)
 * and tested with `node --test` + `node:assert` without any bundler or DOM.
 *
 * EN: Pure, deterministic functions for (a) local per-note deviation stats over
 *     recorded F0 frames, (b) tempo-window segmentation of a recording into
 *     practice notes, (c) practice-history trend computation, and (d) ABRSM
 *     exam entry validation (clamp / total cap / band gate). Thresholds and
 *     maxima are passed IN as parameters so no constant is re-hardcoded here:
 *     the page layer injects EXAM_BAND_THRESHOLDS / EXAM_MAX_TOTAL /
 *     section maxima from ../lib/examStructure (single source of truth).
 *     The 1200*log2 cents law and 440*2^((midi-69)/12) tuning law duplicate
 *     audioEngine.centsDiff / audioEngine.midiToHz — physical constants,
 *     not business-logic duplication; kept local to preserve zero-import
 *     testability. Server-side twin of the cents law: engines/expression/
 *     pitch_center.py.
 *
 * ZH: PerformancePractice + ExamAcademy 的纯函数逻辑(V1.0 工作流 I)。范围:
 *     仅新增本文件; 页面层复用 examStructure/examScoring/audioEngine, 本模块
 *     特意保持零 import, 使其可被 tsc 单独编译并用 node:test + node:assert
 *     独立测试(无打包器、无 DOM)。提供四类纯函数: (a) 录音帧的逐音偏差统计,
 *     (b) 按曲目节拍窗口把录音切分为练习音符, (c) 练习历史趋势计算, (d) 考级
 *     分项录入校验(钳制/总分上限断言/等级门槛)。门槛与满分全部由调用方注入
 *     (页面传入 examStructure 的 EXAM_BAND_THRESHOLDS / EXAM_MAX_TOTAL / 分项
 *     满分, 不在此外面重复硬编码任何常量)。1200*log2 音分律与 440*2^((midi-69)
 *     /12) 律与 audioEngine.centsDiff / audioEngine.midiToHz 相同 — 属物理常量
 *     而非业务逻辑重复, 为保持零 import 可测性而本地实现; 服务端同律镜像见
 *     engines/expression/pitch_center.py。
 */

// ---------------------------------------------------------------------------
// Shared types (mirrors of backend/app/api/expression.py response model)
// ---------------------------------------------------------------------------

/** Mirror of ExpressionAnalysis (POST /api/v1/expression/analyze response). */
export interface ExpressionAnalysisResponse {
  engine: string
  n_frames: number
  n_steady_frames: number
  steady_start_sec: number | null
  steady_end_sec: number | null
  cents_series: number[]
  steady_cents: number[]
  pitch_center_cents: number | null
  pitch_center_hz: number | null
  cents_rms: number | null
  cents_rms_about_center: number | null
  vibrato_detected: boolean
  vibrato_rate_hz: number | null
  vibrato_extent_cents: number | null
  vibrato_peak_dominance: number
  glide_detected: boolean
  glide_direction: string | null
  glide_net_cents: number | null
  notes: string[]
}

/** One voiced recorded frame (unvoiced frames are never recorded/sent). */
export interface RecordedFrame {
  timeSec: number
  f0Hz: number
}

/** Tempo-window of one practice note inside the recording timeline. */
export interface PracticeNoteWindow {
  index: number
  midi: number
  targetHz: number
  startSec: number
  endSec: number
}

/** Local per-note deviation summary (browser-side, no backend involved). */
export interface NoteDeviationSummary {
  index: number
  voicedCount: number
  /** Median cents deviation vs target (pitch-center proxy). */
  centerCents: number | null
  /** RMS of cents deviation vs target over the window. */
  rmsCents: number | null
  meanAbsCents: number | null
}

/** Deviation coloring grade for per-note compare and the live curve. */
export type CentsGrade = 'good' | 'warn' | 'off' | 'none'

/** Aggregated summary over one analysis session (used for history entries). */
export interface AnalysisSessionSummary {
  notesAnalyzed: number
  meanAbsCenterCents: number | null
  meanRmsCents: number | null
  vibratoNotes: number
  glideNotes: number
}

/** One persisted practice-history summary (last 20 kept). */
export interface PracticeHistoryEntry {
  id: string
  timestamp: string
  pieceTitle: string
  notesAnalyzed: number
  meanAbsCenterCents: number | null
  meanRmsCents: number | null
  vibratoNotes: number
  glideNotes: number
  /** Honest provenance marker — deep analysis always came from the API. */
  source: 'expression_api'
}

export type TrendDirection = 'improving' | 'regressing' | 'stable' | 'insufficient'

export interface TrendComparison {
  recentMean: number | null
  overallMean: number | null
  /** recent - overall (on |cents|); negative = recent is closer to target. */
  deltaAbsCents: number | null
  direction: TrendDirection
}

export type ExamBandKey = 'below_pass' | 'pass' | 'merit' | 'distinction'

export interface ExamBandThresholds {
  pass: number
  merit: number
  distinction: number
}

// ---------------------------------------------------------------------------
// Tuning / cents laws (physical constants; mirrored in audioEngine.ts and
// engines/expression/pitch_center.py — see header note)
// ---------------------------------------------------------------------------

/** cents = 1200 * log2(f0 / ref); null for non-finite or non-positive input. */
export function centsDeviation(f0Hz: number, refHz: number): number | null {
  if (!Number.isFinite(f0Hz) || !Number.isFinite(refHz) || f0Hz <= 0 || refHz <= 0) return null
  return 1200 * Math.log2(f0Hz / refHz)
}

/** Equal-tempered tuning law: 440 * 2^((midi-69)/12) (A4 = 440 Hz default). */
export function midiToTargetHz(midi: number, a4Hz = 440): number {
  return a4Hz * Math.pow(2, (midi - 69) / 12)
}

// ---------------------------------------------------------------------------
// Basic statistics
// ---------------------------------------------------------------------------

export function median(values: number[]): number | null {
  if (values.length === 0) return null
  const sorted = [...values].sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2
}

function mean(values: number[]): number | null {
  if (values.length === 0) return null
  return values.reduce((acc, v) => acc + v, 0) / values.length
}

// ---------------------------------------------------------------------------
// (a) Local per-note deviation stats
// ---------------------------------------------------------------------------

/**
 * Local deviation stats for one note window from its voiced F0 frames.
 * ZH: 单音窗口的本地偏差统计(音分中心=中位数, RMS, 平均绝对偏差)。
 */
export function computeNoteDeviationSummary(
  index: number,
  f0HzList: number[],
  targetHz: number,
): NoteDeviationSummary {
  const cents = f0HzList
    .map((f0) => centsDeviation(f0, targetHz))
    .filter((c): c is number => c !== null)
  const center = median(cents)
  const rms =
    cents.length > 0
      ? Math.sqrt(cents.reduce((acc, c) => acc + c * c, 0) / cents.length)
      : null
  const meanAbs = mean(cents.map((c) => Math.abs(c)))
  return {
    index,
    voicedCount: cents.length,
    centerCents: center,
    rmsCents: rms,
    meanAbsCents: meanAbs,
  }
}

/**
 * Deviation coloring grade. Thresholds follow the browser YIN convention in
 * audioEngine.analyzeAudioBuffer (±15 cents = stable frames).
 * ZH: 偏差着色分档(≤15 good / ≤30 warn / >30 off), 与 audioEngine 的 ±15
 *     音分稳定帧口径一致。
 */
export function gradeCents(cents: number | null, goodAbs = 15, warnAbs = 30): CentsGrade {
  if (cents === null || !Number.isFinite(cents)) return 'none'
  const abs = Math.abs(cents)
  if (abs <= goodAbs) return 'good'
  if (abs <= warnAbs) return 'warn'
  return 'off'
}

// ---------------------------------------------------------------------------
// (b) Tempo-window segmentation of a recording into practice notes
// ---------------------------------------------------------------------------

/**
 * Build equal tempo windows for a note sequence from its MusicIR note events.
 * Non-finite/absent durationBeats falls back to 1 beat; bpm <= 0 falls back
 * to 60. windows are strictly ordered, [startSec, endSec) half-open.
 * ZH: 由音序事件生成等宽节拍窗口(时长缺省 1 拍, bpm 非法回退 60), 窗口为
 *     [startSec, endSec) 左闭右开、严格有序。
 */
export function buildPracticeWindows(
  notes: Array<{ midi: number; durationBeats?: number }>,
  bpm: number,
  a4Hz = 440,
): PracticeNoteWindow[] {
  const safeBpm = Number.isFinite(bpm) && bpm > 0 ? bpm : 60
  const secPerBeat = 60 / safeBpm
  const windows: PracticeNoteWindow[] = []
  let cursor = 0
  notes.forEach((n, i) => {
    const beats =
      n.durationBeats !== undefined && Number.isFinite(n.durationBeats) && n.durationBeats > 0
        ? n.durationBeats
        : 1
    const dur = beats * secPerBeat
    windows.push({
      index: i,
      midi: n.midi,
      targetHz: midiToTargetHz(n.midi, a4Hz),
      startSec: cursor,
      endSec: cursor + dur,
    })
    cursor += dur
  })
  return windows
}

/**
 * Shift all windows so that window 0 starts `leadSec` before the first voiced
 * onset (players rarely start exactly at t=0 after pressing record).
 * ZH: 将全部窗口整体平移, 使窗口 0 的起点落在首个发声点前 leadSec 处
 *     (演奏者按下录制后很少从 t=0 立刻起音)。
 */
export function alignWindowsToFirstOnset(
  windows: PracticeNoteWindow[],
  firstOnsetSec: number | null,
  leadSec = 0.1,
): PracticeNoteWindow[] {
  if (windows.length === 0 || firstOnsetSec === null || !Number.isFinite(firstOnsetSec)) {
    return windows
  }
  const shift = firstOnsetSec - leadSec
  return windows.map((w) => ({ ...w, startSec: w.startSec + shift, endSec: w.endSec + shift }))
}

/** First voiced frame time (null when nothing was voiced). */
export function firstOnsetSec(frames: RecordedFrame[]): number | null {
  if (frames.length === 0) return null
  return frames[0].timeSec
}

/**
 * Assign each frame time to its half-open window; -1 when outside all windows.
 * Linear scan with a moving start pointer — frames are time-ordered, so this
 * is O(n + k).
 * ZH: 将每帧时间归入左闭右开窗口, 窗外返回 -1; 帧按时间有序, 用移动起点指针
 *     实现 O(n + k)。
 */
export function assignFramesToWindows(times: number[], windows: PracticeNoteWindow[]): number[] {
  const out: number[] = new Array(times.length).fill(-1)
  let w = 0
  for (let i = 0; i < times.length; i++) {
    const t = times[i]
    while (w < windows.length && t >= windows[w].endSec) w++
    if (w >= windows.length) break
    if (t >= windows[w].startSec) out[i] = w
  }
  return out
}

/**
 * Group recorded voiced frames into per-note frame lists over the (optionally
 * onset-aligned) tempo windows. Frames outside every window are dropped.
 * Returns the effective windows (post-alignment) plus one frame list per
 * window — the caller uses the groups both for local stats (map to f0Hz) and
 * for the /api/v1/expression/analyze request bodies (voiced-only F0/times
 * series; times stay strictly increasing because frames arrive time-ordered).
 * ZH: 把录音发声帧按(可起音对齐的)节拍窗口分组为逐音帧列表; 窗外帧丢弃。
 *     返回对齐后的窗口与每组帧列表 — 调用方既用于本地统计(映射 f0Hz), 也用于
 *     /api/v1/expression/analyze 请求体(仅发声帧的 F0/times 序列; 帧按时间
 *     有序, times 严格递增)。
 */
export function groupFramesByWindow(
  frames: RecordedFrame[],
  windows: PracticeNoteWindow[],
  alignToOnset = true,
): { windows: PracticeNoteWindow[]; groups: RecordedFrame[][] } {
  if (windows.length === 0) return { windows: [], groups: [] }
  const sorted = [...frames].sort((a, b) => a.timeSec - b.timeSec)
  const aligned = alignToOnset ? alignWindowsToFirstOnset(windows, firstOnsetSec(sorted)) : windows
  const groups: RecordedFrame[][] = aligned.map(() => [])
  assignFramesToWindows(
    sorted.map((f) => f.timeSec),
    aligned,
  ).forEach((idx, i) => {
    if (idx >= 0) groups[idx].push(sorted[i])
  })
  return { windows: aligned, groups }
}

/**
 * Full local analysis pass: recorded voiced frames -> per-note deviation
 * summaries over the (optionally onset-aligned) tempo windows.
 * ZH: 本地逐音分析: 录音发声帧 → (可按起音对齐的)节拍窗口上的逐音偏差摘要。
 */
export function analyzeRecordingLocally(
  frames: RecordedFrame[],
  windows: PracticeNoteWindow[],
  alignToOnset = true,
): NoteDeviationSummary[] {
  const { windows: aligned, groups } = groupFramesByWindow(frames, windows, alignToOnset)
  return aligned.map((w, i) =>
    computeNoteDeviationSummary(i, groups[i].map((f) => f.f0Hz), w.targetHz),
  )
}

// ---------------------------------------------------------------------------
// (c) Practice-history trend (recent mean vs all-time mean)
// ---------------------------------------------------------------------------

const HISTORY_MAX_ENTRIES = 20
export const PRACTICE_HISTORY_LIMIT = HISTORY_MAX_ENTRIES

export function trimHistory<T>(entries: T[], max = HISTORY_MAX_ENTRIES): T[] {
  if (entries.length <= max) return entries
  return entries.slice(entries.length - max)
}

/**
 * Aggregate per-note API analyses (null = note skipped / request failed) into
 * one session summary for the history entry.
 * ZH: 把逐音 API 分析结果(null = 跳过/失败的音)聚合为一次会话摘要, 用于
 *     历史记录。
 */
export function aggregateAnalyses(
  analyses: Array<ExpressionAnalysisResponse | null>,
): AnalysisSessionSummary {
  const centers: number[] = []
  const rmses: number[] = []
  let vibratoNotes = 0
  let glideNotes = 0
  for (const a of analyses) {
    if (!a) continue
    if (a.pitch_center_cents !== null && Number.isFinite(a.pitch_center_cents)) {
      centers.push(Math.abs(a.pitch_center_cents))
    }
    if (a.cents_rms !== null && Number.isFinite(a.cents_rms)) rmses.push(a.cents_rms)
    if (a.vibrato_detected) vibratoNotes++
    if (a.glide_detected) glideNotes++
  }
  return {
    notesAnalyzed: analyses.filter((a) => a !== null).length,
    meanAbsCenterCents: mean(centers),
    meanRmsCents: mean(rmses),
    vibratoNotes,
    glideNotes,
  }
}

/**
 * Trend over |pitch-center| values: mean of the last `recentCount` entries vs
 * the all-time mean. `improving` when recent < overall - epsilonCents.
 * ZH: 对 |音分中心| 序列计算趋势: 最近 recentCount 次均值 vs 全期均值;
 *     recent < overall - epsilonCents 记为"改善"。
 */
export function computeAbsCentsTrend(
  absCentsValues: Array<number | null>,
  recentCount = 5,
  epsilonCents = 2,
): TrendComparison {
  const valid = absCentsValues.filter((v): v is number => v !== null && Number.isFinite(v))
  const overall = mean(valid)
  if (valid.length < 2 || overall === null) {
    return { recentMean: null, overallMean: overall, deltaAbsCents: null, direction: 'insufficient' }
  }
  const recent = mean(valid.slice(-recentCount))
  if (recent === null) {
    return { recentMean: null, overallMean: overall, deltaAbsCents: null, direction: 'insufficient' }
  }
  const delta = recent - overall
  const direction: TrendDirection =
    delta < -epsilonCents ? 'improving' : delta > epsilonCents ? 'regressing' : 'stable'
  return { recentMean: recent, overallMean: overall, deltaAbsCents: delta, direction }
}

// ---------------------------------------------------------------------------
// (d) Exam entry validation (ExamAcademy)
// ---------------------------------------------------------------------------

/**
 * Clamp one section entry to [0, max] (integer). null/NaN/'' -> null
 * (unassessed; the total must never fabricate full marks).
 * ZH: 单分项录入钳制到 [0, max] 整数; null/NaN/空串 -> null(未评), 总分绝不
 *     伪造满分。
 */
export function clampSectionScore(raw: number | string | null, max: number): number | null {
  if (raw === null || raw === '') return null
  const n = typeof raw === 'number' ? raw : Number(raw)
  if (!Number.isFinite(n)) return null
  return Math.max(0, Math.min(max, Math.round(n)))
}

/**
 * Hard assertion that a computed total never exceeds the exam cap (150).
 * Returns the boolean so the UI can DISPLAY the assertion result honestly.
 * ZH: 总分不得超过考级上限(150)的硬断言; 返回布尔值供 UI 如实展示断言结果。
 */
export function assertTotalWithinCap(total: number, cap: number): boolean {
  return Number.isFinite(total) && total >= 0 && total <= cap
}

/**
 * Band gate from a running total. Mirrors evaluateAbrsmScore() thresholds in
 * examScoring.ts (pass >= 100, merit >= 120, distinction >= 130) but works on
 * a partial total too — the caller must label a partial band as indicative.
 * ZH: 由当前总分给出分档(≥100 合格 / ≥120 良好 / ≥130 优秀), 门槛由调用方
 *     注入(examStructure.EXAM_BAND_THRESHOLDS); 分项未评完时调用方必须标注
 *     "分档仅供参考"。
 */
export function bandForTotal(
  total: number,
  thresholds: ExamBandThresholds,
): ExamBandKey {
  if (total >= thresholds.distinction) return 'distinction'
  if (total >= thresholds.merit) return 'merit'
  if (total >= thresholds.pass) return 'pass'
  return 'below_pass'
}
