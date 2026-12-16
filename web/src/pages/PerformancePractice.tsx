/**
 * PerformancePractice page (V1.0 Workflow I — Performance Intelligence).
 * Scope: NEW file only. App.tsx routing is mounted by the main agent; this
 * module exports the page component for that integration and does NOT touch
 * App.tsx / main.py / regression scripts / the Ensemble page.
 *
 * EN: Two execution surfaces, honestly separated:
 *   1. Browser-local (no backend): live mic pitch curve on canvas via the
 *      shared YIN estimator (audioEngine.detectPitchYIN), cents deviation vs
 *      the current practice-note target, plus local per-note deviation stats
 *      (median center / RMS) over tempo windows. This is LOCAL computation.
 *   2. Backend-backed: POST /api/v1/expression/analyze (numpy engine
 *      engines/expression/pitch_center.py) per practice note with the
 *      recorded voiced F0/times series — pitch center, cents RMS, vibrato
 *      rate + extent, glide. This is REAL API data; nothing is mocked. When
 *      no backend is configured the deep analysis is refused with an honest
 *      message (never fabricated), while the local curve keeps working.
 *   Practice history (last 20 summaries) and its recent-vs-all-time trend
 *   live in localStorage and are only written after a real API analysis.
 *
 * ZH: PerformancePractice 练习页(V1.0 工作流 I)。范围: 仅新增本文件, App.tsx
 *     路由由主代理统一挂载; 不修改 App.tsx/main.py/回归脚本/Ensemble 页。
 *     V1.0 Q(Phase 2 视觉重构): 仪器面板语域换装 — vs-panel/vs-panel-head 丝印面板、
 *     缝式五联状态条、vs-well 曲线井、四联缝式汇总条、发丝线历史行、等宽数值;
 *     全部 data-testid / 状态机 / localStorage / API 接线零改动。
 *     两条执行面诚实分离:
 *     1. 浏览器本地(无后端): 复用共享 YIN 估计器(audioEngine.detectPitchYIN)
 *        在 canvas 上绘制实时音准曲线(音分偏差 + 目标音高中心线), 并按节拍
 *        窗口给出本地逐音偏差统计(中位中心/RMS) — 纯本地计算。
 *     2. 后端支持: 逐音 POST /api/v1/expression/analyze(numpy 引擎
 *        engines/expression/pitch_center.py), 送入录制的发声帧 F0/times 序列,
 *        输出音准中心/音分 RMS/揉弦速率+幅度/滑音 — 真实 API 数据, 零 Mock。
 *        未配置后端时拒绝深度分析并如实提示(绝不编造), 实时曲线仍可用。
 *     练习历史(最近 20 条摘要)与"最近均值 vs 全期均值"趋势存 localStorage,
 *     且只在真实 API 分析成功后写入。
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { AcademyFeedbackLoop } from '../components/academy/AcademyFeedbackLoop'
import { PracticePlanPanel } from '../components/academy/PracticePlanPanel'
import type { AcademyMeasurementInput } from '../components/academy/academyClient'
import { useI18n } from '../i18n'
import { centsDiff, detectPitchYIN, midiToNoteName, studioSynth } from '../lib/audioEngine'
import { getConfiguredApiBase } from '../data/api'
import { BUILTIN_SCORES, type MusicIRDocTS } from '../lib/musicir'
import { useStudio } from '../lib/studioStore'
import {
  aggregateAnalyses,
  buildPracticeWindows,
  computeAbsCentsTrend,
  computeNoteDeviationSummary,
  gradeCents,
  groupFramesByWindow,
  PRACTICE_HISTORY_LIMIT,
  trimHistory,
  type CentsGrade,
  type ExpressionAnalysisResponse,
  type NoteDeviationSummary,
  type PracticeHistoryEntry,
  type PracticeNoteWindow,
  type RecordedFrame,
} from '../lib/performanceLogic'

// --- Constants (honest limits, no hidden magic) ------------------------------
const MAX_PRACTICE_NOTES = 32
const PITCH_MIN_HZ = 150
const PITCH_MAX_HZ = 1600
const PITCH_CONFIDENCE_GATE = 0.72
const MIN_API_FRAMES = 8
const CURVE_SPAN_SEC = 12
const CURVE_HALF_RANGE_CENTS = 100
const CURVE_GAP_BREAK_SEC = 0.15
const HISTORY_KEY = 'violinsense_pp_history_v1'

/** One voiced live frame, enriched with its capture-time target context. */
interface LiveFrame extends RecordedFrame {
  /** Cents vs the window target at capture time (null outside all windows). */
  cents: number | null
  /** Target midi of the window the frame fell in (null outside). */
  midi: number | null
}

type ApiNoteResult =
  | { ok: true; analysis: ExpressionAnalysisResponse }
  | { ok: false; error: string }

interface NoteAnalysisRow {
  window: PracticeNoteWindow
  local: NoteDeviationSummary
  api: ApiNoteResult | null
}

interface PieceOption {
  id: string
  title: string
  doc: MusicIRDocTS
}

/** Grade -> tailwind text color (mirrors the canvas palette below). */
function gradeTextClass(grade: CentsGrade): string {
  switch (grade) {
    case 'good':
      return 'text-emerald-400'
    case 'warn':
      return 'text-amber-glow'
    case 'off':
      return 'text-error'
    default:
      return 'text-silver-meta'
  }
}

const CANVAS_COLORS = {
  guide: 'rgba(154,164,178,0.55)',
  guideSoft: 'rgba(154,164,178,0.25)',
  good: '#34d399',
  warn: '#fbbf24',
  off: '#f87171',
  frame: 'rgba(154,164,178,0.18)',
  text: 'rgba(154,164,178,0.9)',
} as const

const GRADE_LINE_COLOR: Record<'good' | 'warn' | 'off', string> = {
  good: CANVAS_COLORS.good,
  warn: CANVAS_COLORS.warn,
  off: CANVAS_COLORS.off,
}

function loadHistory(): PracticeHistoryEntry[] {
  try {
    const raw = window.localStorage.getItem(HISTORY_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as PracticeHistoryEntry[]
    if (!Array.isArray(parsed)) return []
    return trimHistory(parsed)
  } catch {
    // localStorage unavailable (private mode / corrupt JSON) — start empty.
    // localStorage 不可用(隐私模式/损坏 JSON) — 从空开始。
    return []
  }
}

function persistHistory(entries: PracticeHistoryEntry[]): void {
  try {
    window.localStorage.setItem(HISTORY_KEY, JSON.stringify(entries))
  } catch {
    // Write failure is non-fatal; the session still shows its own result.
    // 写入失败不致命; 本次会话结果仍在页面上展示。
  }
}

export function PerformancePractice() {
  const { lang } = useI18n()
  const { activeScore } = useStudio()

  // --- Practice piece selection: active score or built-in demo sequences ----
  const pieceOptions: PieceOption[] = useMemo(
    () => [
      {
        id: 'active_score',
        title:
          lang === 'zh'
            ? `当前活页谱：${activeScore.title}`
            : `Active score: ${activeScore.title}`,
        doc: activeScore,
      },
      ...BUILTIN_SCORES.map((doc) => ({ id: doc.id, title: doc.title, doc })),
    ],
    [activeScore, lang],
  )

  const [pieceId, setPieceId] = useState(pieceOptions[0].id)
  const selectedPiece = pieceOptions.find((p) => p.id === pieceId) ?? pieceOptions[0]

  // MusicIR note events -> capped note sequence (honest truncation note)
  const pieceNotes = useMemo(() => {
    const notes = (selectedPiece.doc.parts[0]?.events ?? []).filter(
      (e) => e.kind === 'note' && e.midi !== null,
    )
    return {
      notes: notes.slice(0, MAX_PRACTICE_NOTES),
      truncated: notes.length > MAX_PRACTICE_NOTES,
      totalCount: notes.length,
    }
  }, [selectedPiece])

  // Tempo windows (unshifted; recording start = t 0)
  const windows = useMemo(
    () =>
      buildPracticeWindows(
        pieceNotes.notes.map((n) => ({ midi: n.midi as number, durationBeats: n.duration_beats })),
        selectedPiece.doc.tempo_bpm,
      ),
    [pieceNotes, selectedPiece],
  )

  // --- Mic + recording lifecycle ---------------------------------------------
  const [listening, setListening] = useState(false)
  const [micErr, setMicErr] = useState('')
  const [frameCount, setFrameCount] = useState(0)
  const [liveTarget, setLiveTarget] = useState<{ midi: number; hz: number } | null>(null)
  const [liveCents, setLiveCents] = useState<number | null>(null)
  const [metronomeOn, setMetronomeOn] = useState(false)

  const streamRef = useRef<MediaStream | null>(null)
  const micCtxRef = useRef<AudioContext | null>(null)
  const rafRef = useRef<number | null>(null)
  const bufRef = useRef<Float32Array<ArrayBuffer> | null>(null)
  const t0Ref = useRef<number>(0)
  const framesRef = useRef<LiveFrame[]>([])
  const windowsRef = useRef<PracticeNoteWindow[]>([])
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const uiTickRef = useRef(0)
  const beatRef = useRef(0)
  const metroTimerRef = useRef<number | null>(null)

  // Keep the ref in sync during render so the rAF loop always sees the
  // current piece windows (same pattern as Ensemble's follower ref).
  windowsRef.current = windows

  // --- Practice history (localStorage, last 20, API-backed only) --------------
  const [history, setHistory] = useState<PracticeHistoryEntry[]>(() => loadHistory())
  const trend = useMemo(
    () => computeAbsCentsTrend(history.map((h) => h.meanAbsCenterCents)),
    [history],
  )

  // --- Analysis results --------------------------------------------------------
  const [analyzing, setAnalyzing] = useState(false)
  const [analyzeErr, setAnalyzeErr] = useState('')
  const [rows, setRows] = useState<NoteAnalysisRow[]>([])
  const [sessionSummary, setSessionSummary] = useState<{
    notesAnalyzed: number
    meanAbsCenterCents: number | null
    vibratoNotes: number
    glideNotes: number
  } | null>(null)

  const backendConfigured = getConfiguredApiBase() !== ''

  useEffect(() => {
    return () => stopMic()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function clearRecording() {
    framesRef.current = []
    setFrameCount(0)
    setRows([])
    setSessionSummary(null)
    setAnalyzeErr('')
  }

  function stopMetronome() {
    if (metroTimerRef.current !== null) {
      window.clearInterval(metroTimerRef.current)
      metroTimerRef.current = null
    }
  }

  function startMetronome(bpm: number) {
    stopMetronome()
    beatRef.current = 0
    const beatMs = Math.round((60 / Math.max(40, bpm)) * 1000)
    metroTimerRef.current = window.setInterval(() => {
      studioSynth.playClick(beatRef.current % 4 === 0)
      beatRef.current++
    }, beatMs)
  }

  async function startMic() {
    setMicErr('')
    clearRecording()
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      })
      const AC =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      const ctx = new AC()
      const src = ctx.createMediaStreamSource(stream)
      const analyser = ctx.createAnalyser()
      analyser.fftSize = 2048
      src.connect(analyser)

      streamRef.current = stream
      micCtxRef.current = ctx
      bufRef.current = new Float32Array(analyser.fftSize)
      t0Ref.current = performance.now()
      framesRef.current = []
      setListening(true)
      if (metronomeOn) startMetronome(selectedPiece.doc.tempo_bpm)

      const loop = () => {
        if (!micCtxRef.current || !bufRef.current) return
        analyser.getFloatTimeDomainData(bufRef.current)
        const { f0, confidence } = detectPitchYIN(bufRef.current, micCtxRef.current.sampleRate, {
          minHz: PITCH_MIN_HZ,
          maxHz: PITCH_MAX_HZ,
        })
        const t = (performance.now() - t0Ref.current) / 1000

        if (f0 !== null && confidence >= PITCH_CONFIDENCE_GATE) {
          const wIdx = windowsRef.current.findIndex((w) => t >= w.startSec && t < w.endSec)
          const frame: LiveFrame = {
            timeSec: t,
            f0Hz: f0,
            cents: wIdx >= 0 ? centsDiff(f0, windowsRef.current[wIdx].targetHz) : null,
            midi: wIdx >= 0 ? windowsRef.current[wIdx].midi : null,
          }
          framesRef.current.push(frame)
        }

        drawCurve()
        uiTickRef.current++
        if (uiTickRef.current % 6 === 0) {
          setFrameCount(framesRef.current.length)
          const tNow = (performance.now() - t0Ref.current) / 1000
          const wNow = windowsRef.current.find((w) => tNow >= w.startSec && tNow < w.endSec)
          if (wNow) {
            setLiveTarget({ midi: wNow.midi, hz: wNow.targetHz })
            // Only show a reading while the note is still being played.
            let reading: number | null = null
            for (let i = framesRef.current.length - 1; i >= 0; i--) {
              const f = framesRef.current[i]
              if (tNow - f.timeSec > 0.5) break
              if (f.cents !== null) {
                reading = f.cents
                break
              }
            }
            setLiveCents(reading)
          } else {
            setLiveTarget(null)
            setLiveCents(null)
          }
        }
        rafRef.current = requestAnimationFrame(loop)
      }
      rafRef.current = requestAnimationFrame(loop)
    } catch {
      setMicErr(
        lang === 'zh'
          ? '无法开启麦克风。请授予权限后重试(浏览器本地实时曲线同样需要麦克风)。'
          : 'Microphone unavailable. Grant browser permission and retry (the live local curve also needs the mic).',
      )
      stopMic()
    }
  }

  function stopMic() {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
    stopMetronome()
    streamRef.current?.getTracks().forEach((tr) => tr.stop())
    streamRef.current = null
    if (micCtxRef.current) {
      void micCtxRef.current.close()
      micCtxRef.current = null
    }
    setFrameCount(framesRef.current.length)
    setListening(false)
    setLiveTarget(null)
    setLiveCents(null)
  }

  /** Live cents curve with the target pitch-center line (canvas 2D). */
  function drawCurve() {
    const canvas = canvasRef.current
    if (!canvas) return
    const dpr = window.devicePixelRatio || 1
    const cssW = canvas.clientWidth
    const cssH = canvas.clientHeight
    if (cssW === 0 || cssH === 0) return
    if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
      canvas.width = Math.round(cssW * dpr)
      canvas.height = Math.round(cssH * dpr)
    }
    const g = canvas.getContext('2d')
    if (!g) return
    g.setTransform(dpr, 0, 0, dpr, 0, 0)
    g.clearRect(0, 0, cssW, cssH)

    const half = CURVE_HALF_RANGE_CENTS
    const yOf = (c: number) =>
      cssH / 2 - (Math.max(-half, Math.min(half, c)) / half) * (cssH / 2 - 10)

    // Reference lines: target center (0), ±15 (stable), ±50 (drift)
    const refs: Array<{ c: number; color: string; dash?: number[]; width: number }> = [
      { c: 0, color: CANVAS_COLORS.guide, width: 1.5 },
      { c: 15, color: CANVAS_COLORS.guideSoft, dash: [4, 4], width: 1 },
      { c: -15, color: CANVAS_COLORS.guideSoft, dash: [4, 4], width: 1 },
      { c: 50, color: CANVAS_COLORS.guideSoft, dash: [2, 6], width: 1 },
      { c: -50, color: CANVAS_COLORS.guideSoft, dash: [2, 6], width: 1 },
    ]
    refs.forEach((r) => {
      g.save()
      g.strokeStyle = r.color
      g.lineWidth = r.width
      if (r.dash) g.setLineDash(r.dash)
      g.beginPath()
      g.moveTo(0, yOf(r.c))
      g.lineTo(cssW, yOf(r.c))
      g.stroke()
      g.restore()
    })

    const frames = framesRef.current
    if (frames.length === 0) {
      drawScaleLabels(g, yOf)
      return
    }
    const tNow = frames[frames.length - 1].timeSec
    const tStart = tNow - CURVE_SPAN_SEC
    const xOf = (t: number) => ((t - tStart) / CURVE_SPAN_SEC) * cssW

    // Note-window boundary ticks inside the visible span
    g.strokeStyle = CANVAS_COLORS.frame
    g.lineWidth = 1
    windowsRef.current.forEach((w) => {
      if (w.endSec < tStart || w.startSec > tNow) return
      g.beginPath()
      g.moveTo(xOf(w.endSec), 0)
      g.lineTo(xOf(w.endSec), cssH)
      g.stroke()
    })

    // Cents polyline: stroke a subpath per contiguous same-grade segment
    g.lineWidth = 2
    let open = false
    let currentColor = ''
    for (let i = 0; i < frames.length; i++) {
      const f = frames[i]
      if (f.timeSec < tStart || f.cents === null) {
        if (open) {
          g.stroke()
          open = false
        }
        continue
      }
      const grade = gradeCents(f.cents)
      const color = grade === 'none' ? CANVAS_COLORS.off : GRADE_LINE_COLOR[grade]
      const x = xOf(f.timeSec)
      const y = yOf(f.cents)
      const prev = i > 0 ? frames[i - 1] : null
      const broken =
        !open ||
        color !== currentColor ||
        prev === null ||
        prev.cents === null ||
        prev.timeSec < tStart ||
        f.timeSec - prev.timeSec > CURVE_GAP_BREAK_SEC
      if (broken) {
        if (open) g.stroke()
        currentColor = color
        g.strokeStyle = color
        g.beginPath()
        g.moveTo(x, y)
        open = true
      } else {
        g.lineTo(x, y)
      }
    }
    if (open) g.stroke()

    drawScaleLabels(g, yOf)
  }

  function drawScaleLabels(g: CanvasRenderingContext2D, yOf: (c: number) => number) {
    g.fillStyle = CANVAS_COLORS.text
    g.font = '11px sans-serif'
    g.fillText('+50¢', 6, yOf(50) - 4)
    g.fillText(lang === 'zh' ? '0¢ (目标中心)' : '0¢ (target center)', 6, yOf(0) - 5)
    g.fillText('-50¢', 6, yOf(-50) + 12)
  }

  // --- Deep analysis: POST recorded F0/times to the expression API ------------
  async function runAnalysis() {
    const apiBase = getConfiguredApiBase()
    const frames: RecordedFrame[] = framesRef.current.map((f) => ({
      timeSec: f.timeSec,
      f0Hz: f.f0Hz,
    }))
    if (frames.length === 0) {
      setAnalyzeErr(
        lang === 'zh'
          ? '尚无录音：请先开始练习录制并演奏。'
          : 'No recording yet: start a practice recording first.',
      )
      return
    }
    setAnalyzing(true)
    setAnalyzeErr('')
    setSessionSummary(null)

    // One deterministic grouping pass feeds BOTH the local stats and the API
    // request bodies (voiced-only F0/times per note window).
    const { windows: aligned, groups } = groupFramesByWindow(frames, windowsRef.current, true)
    if (aligned.length === 0) {
      setAnalyzeErr(lang === 'zh' ? '曲目无音符窗口。' : 'The piece has no note windows.')
      setAnalyzing(false)
      return
    }
    const localSummaries = aligned.map((w, i) =>
      computeNoteDeviationSummary(i, groups[i].map((f) => f.f0Hz), w.targetHz),
    )
    setRows(aligned.map((w, i) => ({ window: w, local: localSummaries[i], api: null })))

    // Deep analysis needs the self-hosted numpy engine — refuse honestly
    // rather than fabricating when no backend is configured.
    if (!apiBase) {
      setAnalyzeErr(
        lang === 'zh'
          ? '未配置自托管后端：音准中心/揉弦/滑音深度分析需要后端引擎(在 Model Hub 配置 API 地址后重试)。下方逐音表当前仅含浏览器本地偏差统计(已如实标注为"本地中心")，实时曲线不受影响。'
          : 'No self-hosted backend configured: deep analysis (pitch center / vibrato / glide) requires the backend engine. Configure the API base in Model Hub and retry. The per-note table below currently holds LOCAL deviation stats only (labeled "Local center"); the live curve is unaffected.',
      )
      setAnalyzing(false)
      return
    }

    const apiResults: ApiNoteResult[] = []
    for (let i = 0; i < aligned.length; i++) {
      const groupFrames = groups[i]
      if (groupFrames.length < MIN_API_FRAMES) {
        apiResults.push({ ok: false, error: 'insufficient_frames' })
        setRows((prev) => prev.map((row, ri) => (ri === i ? { ...row, api: apiResults[i] } : row)))
        continue
      }
      try {
        const res = await fetch(`${apiBase}/api/v1/expression/analyze`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            f0_hz: groupFrames.map((f) => f.f0Hz),
            times: groupFrames.map((f) => f.timeSec),
            ref_hz: aligned[i].targetHz,
          }),
        })
        if (!res.ok) {
          let detail = `HTTP ${res.status}`
          try {
            const j = (await res.json()) as { detail?: unknown }
            if (typeof j.detail === 'string') detail = j.detail
          } catch {
            // keep the HTTP status detail
          }
          apiResults.push({ ok: false, error: detail })
        } else {
          apiResults.push({ ok: true, analysis: (await res.json()) as ExpressionAnalysisResponse })
        }
      } catch (err) {
        apiResults.push({ ok: false, error: err instanceof Error ? err.message : String(err) })
      }
      setRows((prev) => prev.map((row, ri) => (ri === i ? { ...row, api: apiResults[i] } : row)))
    }

    const okCount = apiResults.filter((r) => r.ok).length
    if (okCount === 0) {
      setAnalyzeErr(
        lang === 'zh'
          ? '深度分析未得到任何成功结果(窗口内发声帧不足或请求失败)。请按节拍逐音演奏后重试；具体错误见逐音表。'
          : 'No deep-analysis result succeeded (insufficient voiced frames per window or failed requests). Play note-by-note on the beat and retry; see per-note errors in the table.',
      )
      setAnalyzing(false)
      return
    }

    // History: only real API-backed sessions are persisted (last 20).
    const summary = aggregateAnalyses(apiResults.map((r) => (r.ok ? r.analysis : null)))
    const entry: PracticeHistoryEntry = {
      id: `pp_${Date.now().toString(36)}`,
      timestamp: new Date().toISOString(),
      pieceTitle: selectedPiece.title,
      notesAnalyzed: summary.notesAnalyzed,
      meanAbsCenterCents: summary.meanAbsCenterCents,
      meanRmsCents: summary.meanRmsCents,
      vibratoNotes: summary.vibratoNotes,
      glideNotes: summary.glideNotes,
      source: 'expression_api',
    }
    const nextHistory = trimHistory([...history, entry])
    setHistory(nextHistory)
    persistHistory(nextHistory)
    setSessionSummary({
      notesAnalyzed: summary.notesAnalyzed,
      meanAbsCenterCents: summary.meanAbsCenterCents,
      vibratoNotes: summary.vibratoNotes,
      glideNotes: summary.glideNotes,
    })
    setAnalyzing(false)
  }

  function clearHistory() {
    setHistory([])
    persistHistory([])
  }

  // --- Academy 反馈闭环输入(Agent AA) -----------------------------------------
  // 仅由"深度分析成功"的逐音结果构造真实测量: 每个音符一条
  // mean_abs_center_cents(|pitch_center_cents|), 带 note_N 片段定位与时间戳。
  // 没有分析结果就没有测量 → 不建议、不造曲线(诚实闭环)。
  // Academy feedback-loop input (Agent AA): built ONLY from successful deep
  // analysis results — one real mean_abs_center_cents measurement per
  // analyzed note with note_N segment + timestamp. No analysis, no
  // measurement → no suggestions, no trend (honest loop).
  const academyMeasurements: AcademyMeasurementInput[] = useMemo(
    () =>
      rows.flatMap((r) => {
        if (!r.api || !r.api.ok) return []
        const center = r.api.analysis.pitch_center_cents
        if (center === null) return []
        return [
          {
            measurement_id: `pp_note_${r.window.index + 1}`,
            module: 'performance' as const,
            metric: 'mean_abs_center_cents',
            value: Math.abs(center),
            timestamp: r.window.startSec,
            segment: {
              segment_id: `note_${r.window.index + 1}`,
              label: midiToNoteName(r.window.midi),
            },
          },
        ]
      }),
    [rows],
  )

  // --- Render ------------------------------------------------------------------
  const hasFrames = frameCount > 0

  return (
    <div className="space-y-4">
      {/* 页头: 眉标 + 17px 级标题 + 发丝线下缘 (工作站语域, Ensemble 同款页头语法) */}
      {/* Page head: eyebrow + capped title + hairline bottom edge */}
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-outline-variant/40 pb-3">
        <div>
          <div className="vs-eyebrow">
            {lang === 'zh' ? '表现力练习 · Performance Intelligence' : 'PERFORMANCE PRACTICE ROOM'}
          </div>
          <h1 className="mt-1 text-lg font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? '表现力练习室' : 'Performance Practice Room'}
          </h1>
          <p className="mt-1 max-w-3xl text-xs leading-relaxed text-on-surface-variant">
            {lang === 'zh'
              ? '实时音准曲线 + 逐音表现力分析：音准中心 / 偏差 RMS / 揉弦 / 滑音。曲线与本地对照在浏览器本地计算；深度分析走自托管后端引擎(真实 API 数据，无 Mock)。'
              : 'Live intonation curve + per-note expression analysis: pitch center / cents RMS / vibrato / glide. Curve and local compare run in-browser; deep analysis calls the self-hosted engine (real API data, no mocks).'}
          </p>
        </div>
        <div className="flex gap-2">
          <CapabilityTag status="implemented" />
          <CapabilityTag status="backend_required" />
        </div>
      </header>

      {/* Piece selection + recording controls */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? '练习设置 · Setup' : 'Practice Setup'}</span>
          <span className="tabular-metrics text-[11px] text-silver-meta">
            {selectedPiece.title} · {selectedPiece.doc.tempo_bpm} BPM
          </span>
        </div>
        <div className="flex flex-wrap items-end gap-3 px-4 py-3">
          <label className="flex flex-col gap-1 text-xs text-silver-meta">
            <span>{lang === 'zh' ? '练习曲目' : 'Practice piece'}</span>
            <select
              data-testid="pp-piece-select"
              value={pieceId}
              disabled={listening}
              onChange={(e) => {
                setPieceId(e.target.value)
                setRows([])
                setSessionSummary(null)
              }}
              className="studio-input min-w-[260px] rounded-lg px-3 py-2 text-sm text-on-surface"
            >
              {pieceOptions.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </label>
          <div className="flex flex-wrap items-center gap-2 pb-0.5">
            <button
              type="button"
              data-testid="pp-record-start"
              onClick={() => void startMic()}
              disabled={listening}
              className="btn-primary rounded-lg px-4 py-2 text-sm disabled:opacity-50"
            >
              <Icon name="mic" className="text-[16px]" />
              <span>{lang === 'zh' ? '开始练习录制' : 'Start Practice Recording'}</span>
            </button>
            <button
              type="button"
              data-testid="pp-record-stop"
              onClick={stopMic}
              disabled={!listening}
              className="btn-secondary rounded-lg px-4 py-2 text-sm disabled:opacity-50"
            >
              <Icon name="stop_circle" className="text-[16px]" />
              <span>{lang === 'zh' ? '停止' : 'Stop'}</span>
            </button>
            <button
              type="button"
              data-testid="pp-clear-recording"
              onClick={clearRecording}
              disabled={listening || !hasFrames}
              className="btn-secondary rounded-lg px-3 py-2 text-sm disabled:opacity-50"
            >
              {lang === 'zh' ? '清空录音' : 'Clear'}
            </button>
            <label className="flex items-center gap-1.5 pb-0.5 text-xs text-silver-meta">
              <input
                type="checkbox"
                checked={metronomeOn}
                onChange={(e) => {
                  setMetronomeOn(e.target.checked)
                  if (e.target.checked && listening) startMetronome(selectedPiece.doc.tempo_bpm)
                  else stopMetronome()
                }}
                className="accent-primary-container"
              />
              {lang === 'zh' ? '节拍器' : 'Metronome'} ({selectedPiece.doc.tempo_bpm} BPM)
            </label>
          </div>
        </div>
        {/* 实时状态: 缝式五联读数条 (不做五张卡片); data-testid 全部保留在数值格上 */}
        {/* Live telemetry: seamed 5-cell readout strip; data-testids kept on value cells */}
        <div className="vs-strip grid grid-cols-2 gap-px rounded-none border-x-0 border-b-0 border-t border-outline-variant/40 sm:grid-cols-5">
          <div className="vs-readout px-4 py-3">
            <span className="vs-readout-label">{lang === 'zh' ? '录制状态' : 'Capture'}</span>
            <div className="mt-1.5 flex items-center gap-2 text-[13px] font-medium text-on-surface">
              {listening ? (
                <>
                  <span className="vs-status-dot vs-status-dot-danger" />
                  {lang === 'zh' ? '录制中' : 'Recording'}
                </>
              ) : (
                <>
                  <span className="vs-status-dot" style={{ backgroundColor: 'var(--vs-border-strong)' }} />
                  {lang === 'zh' ? '未在录制' : 'Idle'}
                </>
              )}
            </div>
          </div>
          <div className="vs-readout px-4 py-3">
            <span className="vs-readout-label">{lang === 'zh' ? '发声帧' : 'Voiced Frames'}</span>
            <div className="tabular-metrics mt-1 text-xl font-medium text-on-surface" data-testid="pp-frame-count">
              {frameCount}
            </div>
          </div>
          <div className="vs-readout px-4 py-3">
            <span className="vs-readout-label">{lang === 'zh' ? '曲目音符' : 'Notes'}</span>
            <div className="tabular-metrics mt-1 text-xl font-medium text-on-surface">
              {pieceNotes.notes.length}
            </div>
            <div className="vs-readout-unit mt-0.5">
              {pieceNotes.truncated
                ? lang === 'zh'
                  ? `原曲 ${pieceNotes.totalCount} 音 · 取前 ${MAX_PRACTICE_NOTES}`
                  : `first ${MAX_PRACTICE_NOTES} of ${pieceNotes.totalCount}`
                : lang === 'zh'
                  ? '全曲在列'
                  : 'full piece'}
            </div>
          </div>
          <div className="vs-readout px-4 py-3">
            <span className="vs-readout-label">{lang === 'zh' ? '当前目标音' : 'Target'}</span>
            <div className="tabular-metrics mt-1 text-xl font-medium text-primary" data-testid="pp-live-target">
              {liveTarget ? midiToNoteName(liveTarget.midi) : '—'}
            </div>
            <div className="vs-readout-unit mt-0.5">
              {liveTarget ? `${liveTarget.hz.toFixed(1)} Hz` : lang === 'zh' ? '窗口外' : 'outside windows'}
            </div>
          </div>
          <div className="vs-readout px-4 py-3">
            <span className="vs-readout-label">{lang === 'zh' ? '实时偏差' : 'Live Deviation'}</span>
            <div
              className={`tabular-metrics mt-1 text-xl font-medium ${gradeTextClass(gradeCents(liveCents))}`}
              data-testid="pp-live-cents"
            >
              {liveCents !== null ? `${liveCents >= 0 ? '+' : ''}${liveCents.toFixed(1)}¢` : '—'}
            </div>
          </div>
        </div>
        {micErr && (
          <p className="border-t border-outline-variant/40 px-4 py-2.5 text-xs text-error" data-testid="pp-mic-error">
            {micErr}
          </p>
        )}
      </section>

      {/* Live pitch curve */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>
            {lang === 'zh' ? '实时音准曲线 · Live Intonation Curve' : 'Live Intonation Curve'}
          </span>
          <span className="tabular-metrics text-[11px] text-silver-meta">±100¢ · {CURVE_SPAN_SEC}s</span>
        </div>
        <div className="p-4">
          <canvas
            ref={canvasRef}
            data-testid="pp-pitch-curve"
            className="vs-well h-[220px] w-full"
          />
          <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[11px] text-silver-meta">
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-0.5 w-4" style={{ background: CANVAS_COLORS.good }} />
              {lang === 'zh' ? '|偏差| ≤ 15¢' : '|dev| ≤ 15¢'}
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-0.5 w-4" style={{ background: CANVAS_COLORS.warn }} />
              15–30¢
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-0.5 w-4" style={{ background: CANVAS_COLORS.off }} />
              &gt; 30¢
            </span>
            <span>
              {lang === 'zh'
                ? '实线 0¢ = 目标音高中心 · 虚线 ±15¢ / ±50¢ · 竖线 = 音符窗口边界'
                : 'Solid 0¢ = target center · dashed ±15¢ / ±50¢ · vertical lines = note windows'}
            </span>
          </div>
        </div>
      </section>

      {/* Analyze */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? '表现力深度分析 · Expression Analysis' : 'Expression Analysis'}</span>
          <span className="tabular-metrics text-[11px] text-silver-meta">POST /api/v1/expression/analyze</span>
        </div>
        <div className="px-4 py-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs leading-relaxed text-on-surface-variant">
              {lang === 'zh'
                ? '逐音送入自托管 numpy 引擎：音准中心 / 偏差 RMS / 揉弦速率+幅度 / 滑音方向与净偏移。'
                : 'Per-note calls to the self-hosted numpy engine: pitch center / cents RMS / vibrato rate & extent / glide.'}
            </p>
            <button
              type="button"
              data-testid="pp-analyze"
              onClick={() => void runAnalysis()}
              disabled={analyzing || !hasFrames || listening}
              className="btn-primary shrink-0 px-4 py-2 text-sm disabled:opacity-50"
            >
              <Icon name="insights" className="text-[16px]" />
              <span>
                {analyzing
                  ? lang === 'zh' ? '分析中…' : 'Analyzing…'
                  : lang === 'zh' ? '分析录制段' : 'Analyze Recording'}
              </span>
            </button>
          </div>
        {!backendConfigured && (
          <p className="mt-3 border-l-2 border-l-champagne bg-champagne-soft/40 p-2.5 text-xs leading-relaxed text-on-surface-variant">
            {lang === 'zh'
              ? '诚实标注：当前为浏览器本地模式 — 实时曲线与逐音本地对照可用；音准中心/揉弦/滑音深度分析需要自托管后端(numpy 引擎)，未配置时本页绝不伪造该数据。'
              : 'Honest notice: browser-local mode — the live curve and local per-note compare work; deep analysis (pitch center / vibrato / glide) needs the self-hosted numpy engine. Without it, this page never fabricates that data.'}
          </p>
        )}
        {analyzeErr && (
          <p className="mt-2 text-xs text-error" data-testid="pp-analyze-error">
            {analyzeErr}
          </p>
        )}
        {sessionSummary && (
          // 会话汇总: 四联缝式读数条 (Blackmagic 一行等分, 不做四张卡片)
          // Session summary: seamed 4-cell readout strip
          <div data-testid="pp-analysis-summary" className="vs-strip mt-4 grid grid-cols-2 gap-px rounded-none border-x-0 border-b-0 border-t border-outline-variant/40 sm:grid-cols-4">
            {[
              { label: lang === 'zh' ? 'API 分析音符' : 'Notes analyzed', value: String(sessionSummary.notesAnalyzed) },
              {
                label: lang === 'zh' ? '|中心|均值' : 'Mean |center|',
                value:
                  sessionSummary.meanAbsCenterCents !== null
                    ? `${sessionSummary.meanAbsCenterCents.toFixed(1)}¢`
                    : '—',
              },
              { label: lang === 'zh' ? '揉弦音符数' : 'Vibrato notes', value: String(sessionSummary.vibratoNotes) },
              { label: lang === 'zh' ? '滑音音符数' : 'Glide notes', value: String(sessionSummary.glideNotes) },
            ].map((s) => (
              <div key={s.label} className="vs-readout px-4 py-3">
                <span className="vs-readout-label">{s.label}</span>
                <div className="tabular-metrics mt-1 text-xl font-medium text-on-surface">{s.value}</div>
              </div>
            ))}
          </div>
        )}

        {/* Per-note compare table */}
        {rows.length > 0 && (
          <div className="mt-4 overflow-x-auto" data-testid="pp-note-compare">
            <table className="w-full min-w-[720px] text-left text-xs">
              <thead>
                <tr className="border-b border-outline-variant/50 text-left">
                  <th className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wide text-silver-meta">#</th>
                  <th className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wide text-silver-meta">{lang === 'zh' ? '目标音' : 'Target'}</th>
                  <th className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wide text-silver-meta">{lang === 'zh' ? '本地中心(浏览器)' : 'Local center'}</th>
                  <th className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wide text-silver-meta">{lang === 'zh' ? 'API 音准中心' : 'API center'}</th>
                  <th className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wide text-silver-meta">{lang === 'zh' ? 'API RMS(¢)' : 'RMS (¢)'}</th>
                  <th className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wide text-silver-meta">{lang === 'zh' ? '揉弦' : 'Vibrato'}</th>
                  <th className="px-2 pb-2 text-[11px] font-semibold uppercase tracking-wide text-silver-meta">{lang === 'zh' ? '滑音' : 'Glide'}</th>
                </tr>
              </thead>
              <tbody className="text-on-surface-variant">
                {rows.map((row) => {
                  const apiCenter = row.api?.ok ? row.api.analysis.pitch_center_cents : null
                  return (
                    <tr key={row.window.index} className="border-t border-outline-variant/30">
                      <td className="tabular-metrics px-2 py-2 text-silver-meta">{row.window.index + 1}</td>
                      <td className="tabular-metrics px-2 py-2 text-on-surface">
                        {midiToNoteName(row.window.midi)} ({row.window.targetHz.toFixed(1)} Hz)
                      </td>
                      <td className={`tabular-metrics px-2 py-2 ${gradeTextClass(gradeCents(row.local.centerCents))}`}>
                        {row.local.centerCents !== null
                          ? `${row.local.centerCents >= 0 ? '+' : ''}${row.local.centerCents.toFixed(1)}¢ (${row.local.voicedCount}f)`
                          : lang === 'zh' ? '无发声帧' : 'no voiced frames'}
                      </td>
                      <td className={`tabular-metrics px-2 py-2 ${gradeTextClass(gradeCents(apiCenter))}`}>
                        {row.api === null
                          ? lang === 'zh' ? '未请求' : 'not requested'
                          : row.api.ok
                            ? row.api.analysis.pitch_center_cents !== null
                              ? `${row.api.analysis.pitch_center_cents >= 0 ? '+' : ''}${row.api.analysis.pitch_center_cents.toFixed(1)}¢`
                              : '—'
                            : row.api.error === 'insufficient_frames'
                              ? lang === 'zh' ? `帧不足(<${MIN_API_FRAMES})` : `too few frames (<${MIN_API_FRAMES})`
                              : `${lang === 'zh' ? '错误' : 'error'}: ${row.api.error}`}
                      </td>
                      <td className="tabular-metrics px-2 py-2">
                        {row.api?.ok && row.api.analysis.cents_rms !== null
                          ? row.api.analysis.cents_rms.toFixed(1)
                          : '—'}
                      </td>
                      <td className="tabular-metrics px-2 py-2">
                        {row.api?.ok && row.api.analysis.vibrato_detected
                          ? `${row.api.analysis.vibrato_rate_hz?.toFixed(1) ?? '—'} Hz · ±${row.api.analysis.vibrato_extent_cents?.toFixed(0) ?? '—'}¢`
                          : '—'}
                      </td>
                      <td className="tabular-metrics px-2 py-2">
                        {row.api?.ok && row.api.analysis.glide_detected
                          ? `${row.api.analysis.glide_direction === 'up' ? (lang === 'zh' ? '上滑' : 'up') : lang === 'zh' ? '下滑' : 'down'} ${row.api.analysis.glide_net_cents?.toFixed(0) ?? '—'}¢`
                          : '—'}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            <p className="mt-2 text-[11px] text-silver-meta">
              {lang === 'zh'
                ? '偏差着色：绿 ≤15¢ / 黄 ≤30¢ / 红 >30¢。"本地中心"为浏览器逐窗中位数(本地计算)；"API 音准中心/RMS/揉弦/滑音"来自自托管后端引擎的真实响应。'
                : 'Coloring: green ≤15¢ / amber ≤30¢ / red >30¢. "Local center" is the browser-side per-window median (local computation); API columns are real responses from the self-hosted engine.'}
            </p>
          </div>
        )}
        </div>
      </section>

      {/* Practice history + trend (testid lives on the always-present container) */}
      <section className="vs-panel" data-testid="pp-history">
        <div className="vs-panel-head">
          <span>
            {lang === 'zh' ? `练习历史 · Practice History` : 'Practice History'}
          </span>
          <span className="flex items-center gap-3">
            <span className="tabular-metrics text-[11px] text-silver-meta">
              last {PRACTICE_HISTORY_LIMIT} · localStorage
            </span>
            <button
              type="button"
              data-testid="pp-clear-history"
              onClick={clearHistory}
              disabled={history.length === 0}
              className="btn-secondary px-2.5 py-1 text-xs disabled:opacity-50"
            >
              {lang === 'zh' ? '清空历史' : 'Clear history'}
            </button>
          </span>
        </div>
        <div className="px-4 py-3">
          <p className="text-[11px] leading-relaxed text-silver-meta">
            {lang === 'zh'
              ? '仅记录真实 API 分析成功的会话(来源标记 expression_api)；无后端时不产生历史记录。'
              : 'Only sessions with successful real API analyses are recorded (source: expression_api); no backend, no history entries.'}
          </p>
          <div data-testid="pp-trend" className="vs-well mt-3 px-3 py-2.5 text-xs text-on-surface-variant">
            {trend.direction === 'insufficient' || trend.recentMean === null
              ? lang === 'zh'
                ? '趋势：样本不足(需 ≥2 次 API 分析)。'
                : 'Trend: insufficient samples (need ≥2 API analyses).'
              : `${lang === 'zh' ? '趋势' : 'Trend'}: ${lang === 'zh' ? '最近' : 'recent'} ${Math.min(5, history.length)} ${lang === 'zh' ? '次均值' : 'mean'} ${trend.recentMean.toFixed(1)}¢ vs ${lang === 'zh' ? '全期均值' : 'all-time'} ${trend.overallMean?.toFixed(1)}¢ → ${
                  trend.direction === 'improving'
                    ? lang === 'zh' ? '改善(音准更贴近目标)' : 'improving'
                    : trend.direction === 'regressing'
                      ? lang === 'zh' ? '退步(偏差变大)' : 'regressing'
                      : lang === 'zh' ? '稳定' : 'stable'
                } (${trend.deltaAbsCents !== null ? (trend.deltaAbsCents >= 0 ? '+' : '') + trend.deltaAbsCents.toFixed(1) + '¢' : '—'})`}
          </div>
          {history.length === 0 ? (
            <p className="mt-3 text-xs text-silver-meta" data-testid="pp-history-empty">
              {lang === 'zh' ? '暂无练习历史。' : 'No practice history yet.'}
            </p>
          ) : (
            <ul data-testid="pp-history-list" className="mt-1">
              {[...history].reverse().map((h) => (
                <li
                  key={h.id}
                  className="vs-hairline-row flex-wrap gap-x-4 gap-y-1 text-xs"
                >
                  <span className="tabular-metrics text-[11px] text-silver-meta">{new Date(h.timestamp).toLocaleString()}</span>
                  <span className="text-on-surface">{h.pieceTitle}</span>
                  <span className="tabular-metrics text-[11px] text-silver-meta">
                    {lang === 'zh' ? '分析' : 'analyzed'} {h.notesAnalyzed} {lang === 'zh' ? '音' : 'notes'}
                  </span>
                  <span className={`tabular-metrics text-[11px] ${gradeTextClass(gradeCents(h.meanAbsCenterCents))}`}>
                    {h.meanAbsCenterCents !== null
                      ? `${lang === 'zh' ? '|中心|均值' : 'mean |center|'} ${h.meanAbsCenterCents.toFixed(1)}¢`
                      : '—'}
                  </span>
                  <span className="tabular-metrics text-[11px] text-silver-meta">
                    {lang === 'zh' ? '揉弦' : 'vib'} {h.vibratoNotes} · {lang === 'zh' ? '滑音' : 'glide'} {h.glideNotes}
                  </span>
                  <span className="rounded border border-outline-variant/40 px-1.5 py-0.5 text-[10px] text-silver-meta">
                    {h.source}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      {/* Academy 练习闭环 + 练习计划(V1.0 R5 Agent AA): 只消费上方深度分析的
          真实逐音结果; 无测量则如实显示空态。现有面板/数据源零改动。 */}
      {/* Academy feedback loop + practice plan (V1.0 R5 Agent AA): consumes
          only the real per-note deep-analysis results above; honest empty
          states when nothing was measured. Existing panels/data untouched. */}
      <section className="vs-panel" data-testid="pp-academy">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? 'Academy 练习闭环 · Feedback Loop' : 'Academy Feedback Loop'}</span>
          <span className="text-[11px] text-silver-meta">
            {lang === 'zh' ? '规则引擎 · 每条建议附证据' : 'rules engine · every suggestion carries evidence'}
          </span>
        </div>
        <div className="space-y-4 px-4 py-3">
          <AcademyFeedbackLoop
            lang={lang}
            measurements={academyMeasurements}
            note={selectedPiece.title}
            testIdPrefix="pp-academy-loop"
          />
          <PracticePlanPanel
            lang={lang}
            measurements={academyMeasurements}
            defaultGoalKind="intonation"
            testIdPrefix="pp-academy-plan"
          />
        </div>
      </section>
    </div>
  )
}
