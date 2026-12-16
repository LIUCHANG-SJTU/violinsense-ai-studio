import { useEffect, useMemo, useRef, useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { ScoreCanvas } from '../components/ScoreCanvas'
import { OmrPanel, PianoTranscribePanel } from '../components/score/PipelinePanels'
import { PianoRoll } from '../components/score/PianoRoll'
import {
  detectSuspiciousNotes,
  SuspiciousNotesPanel,
} from '../components/score/SuspiciousNotesPanel'
import { VersionComparePanel } from '../components/score/VersionComparePanel'
import { WorkspacePanel } from '../components/score/WorkspacePanel'
import { useI18n } from '../i18n'
import { midiToNoteName, studioSynth } from '../lib/audioEngine'
import { InstrumentAudioEngine } from '../lib/instrumentAudio'
import {
  applyEditOp,
  applyEditOps,
  beatsPerMeasureOf,
  canRedo,
  canUndo,
  createEditSession,
  deleteNote as deleteNoteOp,
  diffToNoteOps,
  docWithEvents,
  eventsEqual,
  eventsFromDoc,
  newEventId,
  redoEdit,
  undoEdit,
  type EditSession,
  type ScoreEditOp,
} from '../lib/scoreEditor'
import {
  BUILTIN_SCORES,
  applyRepairTS,
  arrangeScoreTS,
  detectRepairCandidatesTS,
  midiBytesToMusicIR,
  musicirToMidiBytes,
  musicirToMusicXML,
  musicxmlToMusicIR,
  triggerFileDownload,
  type ArrangementMode,
  type ArrangementReportTS,
  type InstrumentKind,
  type MusicIRDocTS,
  type ScoreEventTS,
} from '../lib/musicir'
import {
  arrangeNotesServer,
  eventsToArrangeInput,
  renderScoreAudio,
  type ArrangeServerResult,
} from '../lib/scoreStudioClient'
import {
  cancelTranscriptionJob,
  exportScoreStudioMidi,
  exportScoreStudioMusicXml,
  fetchTranscriptionJob,
  fetchTranscriptionMidi,
  transcribeAudioFile,
  updateScoreStudioNotes,
} from '../data/api'
import type { TranscriptionJobStatus } from '../data/types'
import { adaptBackendMusicIR, MusicIRAdaptError } from '../lib/transcribeAdapter'
import { useStudio } from '../lib/studioStore'

// GM 音色号(InstrumentAudioEngine 采样请求 /api/v1/ensemble/instruments/{program}/{key}.wav)
// GM program numbers for the sample-engine audition path.
const PROGRAM_BY_INSTRUMENT: Record<InstrumentKind, number> = { violin: 40, piano: 0, guitar: 25 }

/**
 * TS 文档 → 后端 MusicIR dict(FluidSynth 渲染端点入参)。
 * 逐字段投影(ScorePartTS 无 midi_program → 按 instrument 映射 GM program),
 * 与 engines/synthesis/fluidsynth_adapter 的 GM_PROGRAMS 对齐。
 * TS doc -> backend MusicIR dict (render endpoint payload). Field-by-field
 * projection; midi_program derived from instrument to match the adapter's
 * GM_PROGRAMS.
 */
function docToRenderPayload(doc: MusicIRDocTS): Record<string, unknown> {
  // 与 engines/synthesis/fluidsynth_adapter.GM_PROGRAMS 对齐(violin 40 / piano 0 / guitar 24)
  // Aligned with the adapter's GM_PROGRAMS (violin 40 / piano 0 / guitar 24).
  const RENDER_PROGRAM: Record<InstrumentKind, number> = { violin: 40, piano: 0, guitar: 24 }
  return {
    title: doc.title,
    tempo_bpm: doc.tempo_bpm,
    time_signature: doc.time_signature,
    key_signature: doc.key_signature,
    parts: doc.parts.map((p) => ({
      part_id: p.part_id,
      name: p.name,
      instrument: p.instrument,
      clef: p.clef,
      midi_program: RENDER_PROGRAM[p.instrument] ?? 0,
      events: p.events.map((e) => ({
        event_id: e.event_id,
        kind: e.kind,
        measure: e.measure,
        onset_beats: e.onset_beats,
        duration_beats: e.duration_beats,
        voice: e.voice,
        midi: e.midi,
        pitch_name: e.pitch_name,
        velocity: 80,
      })),
    })),
  }
}

export function ScoreStudio() {
  const { lang } = useI18n()
  const {
    activeScore,
    setActiveScore,
    pushScoreVersion,
    undoScore,
    redoScore,
    canUndoScore,
    canRedoScore,
    savedScores,
    saveCurrentScoreToLibrary,
    backendHealth,
  } = useStudio()

  const [targetInstrument, setTargetInstrument] = useState<InstrumentKind>('violin')
  const [arrMode, setArrMode] = useState<ArrangementMode>('faithful')
  const [arrReport, setArrReport] = useState<ArrangementReportTS | null>(null)
  const [playingId, setPlayingId] = useState<string | null>(null)
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null)
  const [loopStartMeasure, setLoopStartMeasure] = useState<number>(1)
  const [loopEndMeasure, setLoopEndMeasure] = useState<number>(4)
  const [saveToast, setSaveToast] = useState('')
  const [importError, setImportError] = useState('')
  const [txFile, setTxFile] = useState<File | null>(null)
  const [txInstrument, setTxInstrument] = useState('piano')
  const [txJobId, setTxJobId] = useState('')
  const [txStatus, setTxStatus] = useState<TranscriptionJobStatus | null>(null)
  const [txBusy, setTxBusy] = useState(false)
  const [txError, setTxError] = useState('')
  const [txNotice, setTxNotice] = useState('')
  // Score Studio(B1→F) 音符表格状态: 导出走服务端端点, 编辑走草稿会话
  // Score Studio (B1→F) note-table state: server-side exports, draft-session edits.
  const [ssBusy, setSsBusy] = useState(false)
  const [ssError, setSsError] = useState('')
  const [pitchDrafts, setPitchDrafts] = useState<Record<string, string>>({})
  // V1.0-F 工作站: 草稿编辑会话(undo/redo) + 播放光标 + 试听速度 + 采样引擎
  // V1.0-F workstation: draft edit session (undo/redo) + play cursor + audition tempo + sample engine.
  const [session, setSession] = useState<EditSession | null>(null)
  const [cursorOnset, setCursorOnset] = useState<number | null>(null)
  const [ssTempo, setSsTempo] = useState<number>(activeScore.tempo_bpm)
  const [playNotice, setPlayNotice] = useState('')
  const [addOnsetDraft, setAddOnsetDraft] = useState('')
  const [commitMsg, setCommitMsg] = useState('')
  // R5 Agent X 旗舰工作站扩展: 管线溯源 / 三版本 / 渲染 / 服务器编配 / 纠错
  // R5 Agent X flagship-workstation state: pipeline provenance / three-version
  // compare / FluidSynth render / server arrange / suspicious-note audit.
  const [pipelineMeta, setPipelineMeta] = useState<{
    source: 'basic_pitch' | 'audiveris' | 'transkun'
    engine: string | null
    jobId: string
    durationSec: number | null
    nNotes: number | null
  } | null>(null)
  const [originalEvents, setOriginalEvents] = useState<ScoreEventTS[] | null>(null)
  const [renderBusy, setRenderBusy] = useState(false)
  const [renderError, setRenderError] = useState('')
  const [renderUrl, setRenderUrl] = useState<string | null>(null)
  const [renderSha, setRenderSha] = useState('')
  const renderBlobRef = useRef<Blob | null>(null)
  const [arrangeBusy, setArrangeBusy] = useState(false)
  const [arrangeServer, setArrangeServer] = useState<ArrangeServerResult | null>(null)
  const [arrangeError, setArrangeError] = useState('')
  const engineRef = useRef<InstrumentAudioEngine | null>(null)
  const rafRef = useRef<number | null>(null)
  // 播放代计数: stop/重入使在途异步排程(initialize/prefetch)作废
  // Playback generation counter: stop/re-entry invalidates in-flight async scheduling.
  const playSeqRef = useRef(0)
  const txPollRef = useRef<number | null>(null)
  const timersRef = useRef<number[]>([])

  const part = activeScore.parts[0]
  // 草稿优先: 谱面/表格/播放统一读编辑会话; 会话缺失时回退已提交事件
  // Draft-first: canvas/table/playback all read the edit session; fall back to committed events.
  const events = session ? session.present : eventsFromDoc(activeScore)
  const beatsPerMeasure = beatsPerMeasureOf(activeScore)
  const committedEvents = part?.events ?? []
  const dirty = session ? !eventsEqual(session.present, session.baseline) : false
  const maxMeasure = Math.max(1, ...events.map((e) => e.measure))
  const tailOnset = events.length
    ? Number((events[events.length - 1].onset_beats + events[events.length - 1].duration_beats).toFixed(3))
    : 0
  const repairs = useMemo(() => detectRepairCandidatesTS(activeScore), [activeScore])
  // R5-X: 可疑音符审计(规则启发式, 非模型置信度 — 引擎不输出逐音符置信度)
  // R5-X: suspicious-note audit (rule heuristics, NOT model confidence).
  const suspicious = useMemo(
    () => detectSuspiciousNotes(events, (part?.instrument ?? 'violin') as InstrumentKind),
    [events, part?.instrument],
  )
  const suspiciousIds = useMemo(
    () => new Set(suspicious.map((s) => s.eventId)),
    [suspicious],
  )
  const selectedEvent = events.find((e) => e.event_id === selectedEventId) ?? events[0] ?? null

  // 会话重同步: 已提交事件未变(如仅改 BPM)→保留草稿; 已变(切谱/服务器编辑/提交)→重置
  // Resync: keep the draft when committed events are unchanged; reset when they moved.
  useEffect(() => {
    const committed = eventsFromDoc(activeScore)
    const bpm = beatsPerMeasureOf(activeScore)
    setSession((prev) =>
      prev && eventsEqual(prev.baseline, committed)
        ? { ...prev, beatsPerMeasure: bpm }
        : createEditSession(committed, bpm),
    )
    setSsTempo(Math.max(40, Math.min(240, Math.round(activeScore.tempo_bpm))))
  }, [activeScore])

  function stopPlayback() {
    playSeqRef.current += 1 // 在途异步排程作废 / invalidate in-flight async scheduling
    timersRef.current.forEach((id) => window.clearTimeout(id))
    timersRef.current = []
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
    engineRef.current?.allNotesOff()
    setPlayingId(null)
    setCursorOnset(null)
  }

  // 卸载清理: 计时器/rAF/发声/渲染 Blob URL 全部回收
  // Unmount cleanup: timers, rAF, voices and the render blob URL.
  useEffect(() => () => {
    stopPlayback()
    if (renderUrl !== null) window.URL.revokeObjectURL(renderUrl)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  /**
   * R5-X: FluidSynth 真实离线渲染(后端 /score-studio-ext/render-audio)。
   * 返回确定性 WAV; 引擎不可用(缺 lib/SoundFont)时后端显式 503 — 如实展示,
   * 绝不用前端合成器冒充 FluidSynth 渲染结果。
   * R5-X: real FluidSynth offline render via the backend endpoint. Returns a
   * deterministic WAV; a missing lib/soundfont surfaces the backend's explicit
   * 503 — the frontend synth is never presented as FluidSynth output.
   */
  async function handleFluidRender() {
    if (renderBusy) return
    setRenderError('')
    setRenderBusy(true)
    const payload = docToRenderPayload(activeScore)
    const bytes = await renderScoreAudio(payload, Math.max(40, Math.min(240, Math.round(ssTempo) || activeScore.tempo_bpm)), (msg) => setRenderError(msg))
    setRenderBusy(false)
    if (!bytes) return
    if (renderUrl !== null) window.URL.revokeObjectURL(renderUrl)
    const blob = new Blob([bytes.buffer as ArrayBuffer], { type: 'audio/wav' })
    renderBlobRef.current = blob
    setRenderUrl(window.URL.createObjectURL(blob))
    setRenderSha(`${bytes.length} B`)
  }

  function downloadRender() {
    if (!renderBlobRef.current) return
    // Blob URL 下载(真实 FluidSynth WAV 产物) / Blob-URL download of the real WAV
    const url = window.URL.createObjectURL(renderBlobRef.current)
    const a = document.createElement('a')
    a.href = url
    a.download = `${activeScore.id}_fluidsynth.wav`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    window.URL.revokeObjectURL(url)
  }

  /**
   * R5-X: 服务器编配(/api/v1/arrange) — 与本地 arrangeScoreTS 并列的真实后端
   * 入口; 返回的音符按草稿音符序回填(setPitch, 折入单步撤销), unplayable
   * 计数如实展示。
   * R5-X: server-side arrangement via the existing /api/v1/arrange endpoint;
   * returned notes are written back by draft order as one undoable batch, with
   * the unplayable count surfaced honestly.
   */
  async function handleServerArrange() {
    if (arrangeBusy) return
    setArrangeError('')
    setArrangeServer(null)
    setArrangeBusy(true)
    const res = await arrangeNotesServer(
      eventsToArrangeInput(events), targetInstrument, 'dp', (msg) => setArrangeError(msg))
    setArrangeBusy(false)
    if (!res) return
    setArrangeServer(res)
    // 回填: notes[].index 对齐 eventsToArrangeInput 过滤后的音符序
    // Write-back: notes[].index aligns with the note-only filtered order.
    const noteIdx: number[] = []
    events.forEach((e) => {
      if (e.kind === 'note' && e.midi !== null) noteIdx.push(events.indexOf(e))
    })
    const ops: ScoreEditOp[] = []
    res.notes.forEach((n) => {
      const ev = events[noteIdx[n.index]]
      if (!ev || n.unplayable || n.midi < 0 || n.midi === ev.midi) return
      ops.push({ type: 'setPitch', eventId: ev.event_id, midi: n.midi })
    })
    if (ops.length > 0) {
      setSession((prev) => (prev
        ? applyEditOps(prev, ops, `server arrange (${targetInstrument}): ${ops.length} note(s)`)
        : prev))
      window.setTimeout(() => setPlayingId(null), 0)
    }
  }

  /**
   * 试听播放(F): 复用 InstrumentAudioEngine 按 onset 排程 — noteOn 给 AudioContext
   * 绝对时刻(whenCtx = t0 + (onset-base)*spb), noteOff 用计时器; 光标用 rAF 按
   * 音频时钟推进(engine 路径与采样精确对齐)。采样不可达(后端未连接)时如实
   * 提示并回退内置合成器(studioSynth.delaySec 排程) — 不静默伪造引擎行为。
   * Audition playback reusing InstrumentAudioEngine with onset scheduling via
   * absolute AudioContext times; cursor follows via rAF on the audio clock.
   * Falls back to the built-in synth with an honest notice when samples are
   * unreachable (backend offline) — never fakes engine behavior silently.
   */
  async function handlePlay(useLoopRange: boolean) {
    stopPlayback()
    const seq = playSeqRef.current // 本代播放令牌; stop/重入后失效
    if (!session) return
    const filtered = useLoopRange
      ? session.present.filter((e) => e.measure >= loopStartMeasure && e.measure <= loopEndMeasure)
      : session.present
    if (!filtered.length) return
    const bpm = Math.max(40, Math.min(240, Math.round(ssTempo) || activeScore.tempo_bpm))
    const secPerBeat = 60 / bpm
    const baseBeat = filtered[0].onset_beats
    const lastEv = filtered[filtered.length - 1]
    const totalSec = (lastEv.onset_beats - baseBeat + lastEv.duration_beats) * secPerBeat

    const engine = engineRef.current ?? new InstrumentAudioEngine()
    engineRef.current = engine
    let engineReady = false
    try {
      await engine.initialize() // 用户手势内解锁 AudioContext
      if (playSeqRef.current !== seq) return // 播放已被 stop/新播放取代
      engineReady = engine.state === 'ready' && engine.audioContextState === 'running'
    } catch {
      engineReady = false
    }
    const instrument = part?.instrument ?? 'violin'
    const program = PROGRAM_BY_INSTRUMENT[instrument]
    if (engineReady) {
      // 批量预取去重钳制(48..84 引擎采样域); 全部失败→回退, 部分失败→警示
      const keys = new Set(
        filtered
          .filter((e) => e.kind === 'note' && e.midi !== null)
          .map((e) => Math.max(48, Math.min(84, e.midi as number))),
      )
      const pf = await engine.prefetch([...keys].map((key) => ({ program, key })))
      if (playSeqRef.current !== seq) return // 预取期间被 stop/新播放取代
      if (pf.total > 0 && pf.rejected === pf.total) {
        engineReady = false
        setPlayNotice(
          lang === 'zh'
            ? '采样引擎不可用(后端未连接) — 已回退内置合成器试听'
            : 'sample engine unavailable (backend offline) — fell back to the built-in synth',
        )
      } else if (pf.rejected > 0) {
        setPlayNotice(
          lang === 'zh'
            ? `部分音色缺失(${pf.rejected}/${pf.total}) — 缺失音高将静默跳过`
            : `some samples missing (${pf.rejected}/${pf.total}) — missing pitches will be skipped`,
        )
      } else {
        setPlayNotice('')
      }
    } else {
      setPlayNotice(
        lang === 'zh'
          ? '采样引擎未就绪 — 使用内置合成器试听'
          : 'sample engine not ready — auditioning with the built-in synth',
      )
    }

    const epoch = engine.newGeneration()
    engine.currentEpoch = epoch // stopPlayback.allNotesOff 依赖 currentEpoch 精确作废本代
    const t0Ctx = engine.audioContextTime
    const t0Perf = performance.now()

    filtered.forEach((ev, i) => {
      if (ev.kind !== 'note' || ev.midi === null) return
      const offsetSec = Math.max(0, (ev.onset_beats - baseBeat) * secPerBeat)
      const durSec = Math.max(0.25, ev.duration_beats * secPerBeat * 0.95)
      if (engineReady) {
        const when = t0Ctx + offsetSec
        void engine.noteOn(epoch, i, 0, program, ev.midi, 80, when).catch(() => undefined)
        timersRef.current.push(
          window.setTimeout(() => engine.noteOff(epoch, i), (offsetSec + durSec) * 1000),
        )
      } else {
        studioSynth.playNote(ev.midi, durSec, instrument, 0.7, offsetSec)
      }
      timersRef.current.push(window.setTimeout(() => setPlayingId(ev.event_id), offsetSec * 1000))
    })

    // 播放光标: rAF 按实际时钟推进(engine=AudioContext 时钟 / 回退=performance)
    const elapsedSec = () =>
      engineReady ? engine.audioContextTime - t0Ctx : (performance.now() - t0Perf) / 1000
    const tick = () => {
      const e = elapsedSec()
      if (e >= 0) setCursorOnset(baseBeat + e / secPerBeat)
      rafRef.current = window.requestAnimationFrame(tick)
    }
    rafRef.current = window.requestAnimationFrame(tick)
    timersRef.current.push(window.setTimeout(() => stopPlayback(), totalSec * 1000 + 250))
  }

  function playScore(useLoopRange = false) {
    void handlePlay(useLoopRange)
  }

  // --- F 编辑操作: 全部走 scoreEditor 草稿会话(纯函数 + immutable 撤销/重做快照) ---
  // 编辑先入草稿(present), 由"提交编辑"写回: 转录任务→服务器覆盖层(PUT ops diff),
  // 本地乐谱→pushScoreVersion。绝对 onset 语义(不 repack), 与后端覆盖层一致。
  function applyOp(op: ScoreEditOp, summary: string) {
    setSession((prev) => (prev ? applyEditOp(prev, op, summary) : prev))
  }

  function addEvent(kind: 'note' | 'rest') {
    if (!session) return
    const last = events[events.length - 1]
    const tail = last ? Number((last.onset_beats + last.duration_beats).toFixed(3)) : 0
    // 指定 onset 插入: ss-onset-input 有合法值时用它, 否则接续尾部
    const parsed = Number(addOnsetDraft)
    const onset =
      addOnsetDraft.trim() !== '' && Number.isFinite(parsed) && parsed >= 0 ? parsed : tail
    const midi = kind === 'note' ? selectedEvent?.midi ?? 69 : 0
    const id = newEventId()
    applyOp(
      { type: 'addNote', eventId: id, kind, midi, onsetBeats: onset, durationBeats: 1 },
      kind === 'note' ? `Added note ${midiToNoteName(midi)} @ ${onset} beats` : `Added 1-beat rest @ ${onset} beats`,
    )
    setSelectedEventId(id)
    if (kind === 'note') studioSynth.playNote(midi, 0.45, part?.instrument ?? 'violin', 0.65)
  }

  function transposeSelected(delta: number) {
    if (!selectedEvent || selectedEvent.kind !== 'note' || selectedEvent.midi === null) return
    const nextMidi = Math.max(36, Math.min(96, selectedEvent.midi + delta))
    studioSynth.playNote(nextMidi, 0.45, part?.instrument ?? 'violin', 0.7)
    applyOp(
      { type: 'setPitch', eventId: selectedEvent.event_id, midi: nextMidi },
      `Transposed ${selectedEvent.pitch_name} → ${midiToNoteName(nextMidi)}`,
    )
  }

  function changeSelectedDuration(dur: number) {
    if (!selectedEvent) return
    applyOp(
      { type: 'setDuration', eventId: selectedEvent.event_id, durationBeats: dur },
      `Set duration to ${dur} beat(s)`,
    )
  }

  function deleteSelected() {
    if (!selectedEvent || events.length <= 1) return
    applyOp(
      { type: 'deleteNote', eventId: selectedEvent.event_id },
      `Deleted event ${selectedEvent.pitch_name ?? 'rest'}`,
    )
    setSelectedEventId(null)
  }

  function undoDraft() {
    setSession((prev) => (prev ? undoEdit(prev) : prev))
  }

  function redoDraft() {
    setSession((prev) => (prev ? redoEdit(prev) : prev))
  }

  /**
   * 提交编辑: 草稿 vs 已提交态 → NoteOp diff(scoreEditor.diffToNoteOps)。
   * 转录任务(succeeded)→ PUT 服务器覆盖层并载入返回文档; 其它 → 本地 pushScoreVersion。
   * Commit routes draft edits to the server overlay (transcription jobs) or to a
   * local score version (builtin/imported scores).
   */
  async function commitEdits() {
    if (!session || !dirty || ssBusy) return
    const ops = diffToNoteOps(committedEvents, session.present)
    // R5-X: 覆盖层词汇(set_pitch/delete/add)不含 voice — 纯声部变更 ops 为空
    // 时如实地走本地版本持久化(不假装服务器已保存声部), 也不静默丢弃。
    // R5-X: voice-only changes produce no overlay ops (set_pitch/delete/add
    // vocabulary); they persist honestly to a local version instead of being
    // silently dropped or faked as server-saved.
    if (!ops.length && !dirty) return
    const toServer = txJobId && txStatus === 'succeeded' && ops.length > 0
    const summaryZh = ops.length > 0
      ? `已提交 ${ops.length} 条编辑${toServer ? '到服务器覆盖层' : '到本地乐谱'}`
      : `已提交声部编辑到本地乐谱(服务器覆盖层不支持声部, 如实本地持久化)`
    const summaryEn = ops.length > 0
      ? `committed ${ops.length} edit(s)${toServer ? ' to the server overlay' : ' to the local score'}`
      : 'committed voice edits to the local score (overlay vocabulary has no voice op — honest local persistence)'
    setCommitMsg('')
    if (toServer) {
      setSsBusy(true)
      setSsError('')
      const view = await updateScoreStudioNotes(txJobId, ops)
      setSsBusy(false)
      if (!view || !view.musicir) {
        setSsError(
          lang === 'zh'
            ? '提交失败 — 后端拒绝或不可达(需已成功的转录任务)'
            : 'commit failed — backend rejected or unreachable (needs a succeeded transcription job)',
        )
        return
      }
      try {
        const { doc } = adaptBackendMusicIR(view.musicir, txJobId)
        setActiveScore(doc) // 会话按新 baseline 重同步 → dirty 清零
      } catch (e) {
        console.warn('committed musicir adapt failed', e)
        setSsError(lang === 'zh' ? '提交结果适配失败' : 'failed to adapt committed result')
        return
      }
    } else {
      pushScoreVersion(docWithEvents(activeScore, session.present, `score-studio edit: ${ops.length} op(s)`))
    }
    setCommitMsg(lang === 'zh' ? summaryZh : summaryEn)
    window.setTimeout(() => setCommitMsg(''), 3000)
  }

  function runArrangement() {
    const { arranged, report } = arrangeScoreTS(activeScore, targetInstrument, arrMode)
    pushScoreVersion(arranged)
    setArrReport(report)
  }

  async function handleImportFile(file: File) {
    setImportError('')
    try {
      const lower = file.name.toLowerCase()
      if (lower.endsWith('.mid') || lower.endsWith('.midi')) {
        const buf = new Uint8Array(await file.arrayBuffer())
        const parsed = midiBytesToMusicIR(buf, file.name.replace(/\.(mid|midi)$/i, ''))
        setActiveScore(parsed)
        setArrReport(null)
      } else {
        const text = await file.text()
        const parsed = musicxmlToMusicIR(text, file.name.replace(/\.(musicxml|xml)$/i, ''))
        setActiveScore(parsed)
        setArrReport(null)
      }
    } catch {
      setImportError(
        lang === 'zh'
          ? '导入失败，请确认文件为有效的 .musicxml / .xml 或 .mid 格式。'
          : 'Import failed. Please provide a valid .musicxml / .xml or .mid file.',
      )
    }
  }

  // --- 音频转谱(V0.5-A): 真实任务提交/轮询/取消/载入 -------------------
  const stopTxPoll = () => {
    if (txPollRef.current !== null) {
      window.clearInterval(txPollRef.current)
      txPollRef.current = null
    }
  }

  async function loadTranscriptionResult(jobId: string) {
    // 优先: 后端返回并经校验的 MusicIR JSON(逐字段适配, 不用 as 强转);
    // 适配失败回退 MIDI 解析路径(musicir.ts 现有解析器)。
    const job = await fetchTranscriptionJob(jobId)
    if (!job) {
      setTxError(lang === 'zh' ? '无法获取任务结果' : 'failed to fetch job result')
      return
    }
    const title = `Transcription ${jobId.slice(0, 8)}`
    if (job.musicir) {
      try {
        const { doc, tentativeFields } = adaptBackendMusicIR(job.musicir, jobId)
        setActiveScore(doc)
        // R5-X: 记录引擎输出快照(三版本对照的"原始") + 溯源元数据
        // R5-X: snapshot the engine output (the "original" version) + provenance.
        setOriginalEvents(eventsFromDoc(doc))
        setPipelineMeta({ source: 'basic_pitch', engine: 'basic_pitch', jobId, durationSec: null, nNotes: doc.parts[0]?.events.length ?? null })
        setTxNotice(
          lang === 'zh'
            ? `载入 ${doc.parts[0]?.events.length ?? 0} 个音符${tentativeFields.length ? '（节拍/调号为暂定值，可修改）' : ''}`
            : `loaded ${doc.parts[0]?.events.length ?? 0} notes${tentativeFields.length ? ' (tempo/key are tentative — editable)' : ''}`,
        )
        return
      } catch (e) {
        setTxNotice(
          lang === 'zh' ? 'MusicIR 适配失败，已回退 MIDI 解析' : 'MusicIR adapt failed; fell back to MIDI parse',
        )
        console.warn('musicir adapt failed', e)
      }
    }
    const bytes = await fetchTranscriptionMidi(jobId)
    if (!bytes) {
      setTxError(lang === 'zh' ? 'MIDI 产物缺失' : 'midi artifact missing')
      return
    }
    const parsed = midiBytesToMusicIR(bytes, title)
    setActiveScore(parsed)
    setOriginalEvents(eventsFromDoc(parsed))
    setPipelineMeta({ source: 'basic_pitch', engine: 'basic_pitch', jobId, durationSec: null, nNotes: parsed.parts[0]?.events.length ?? null })
    setTxNotice(lang === 'zh' ? '已载入(MIDI 解析路径)' : 'loaded (MIDI parse path)')
  }

  /**
   * R5-X: OMR(Audiveris) / 钢琴转录(Transkun) 管线成功回调 — 逐字段适配后
   * 载入工作台; 溯源(source/jobId/耗时/音符数)如实落状态。适配失败显式报错
   * (不静默载入坏文档)。
   * R5-X: OMR / piano-transcription success callback — field-validated adapt
   * then load; provenance is recorded honestly; adapt failures error out.
   */
  function handlePipelineLoaded(
    musicir: unknown,
    meta: { engine: string | null; jobId: string; durationSec: number | null; nNotes: number | null },
  ) {
    try {
      const { doc } = adaptBackendMusicIR(musicir, meta.jobId)
      stopPlayback()
      setActiveScore(doc)
      setOriginalEvents(eventsFromDoc(doc))
      setPipelineMeta({
        source: meta.engine === 'audiveris' ? 'audiveris' : 'transkun',
        engine: meta.engine,
        jobId: meta.jobId,
        durationSec: meta.durationSec,
        nNotes: meta.nNotes ?? doc.parts[0]?.events.length ?? null,
      })
      setTxError('')
    } catch (e) {
      console.warn('pipeline musicir adapt failed', e)
      setTxError(lang === 'zh'
        ? '引擎返回的 MusicIR 校验失败 — 未载入(不静默装坏文档)'
        : 'engine MusicIR failed validation — not loaded (no silent bad docs)')
    }
  }

  async function handleTranscribeSubmit() {
    setTxError('')
    setTxNotice('')
    if (!txFile) return
    if (!backendHealth) {
      setTxError(
        lang === 'zh'
          ? '未连接自托管后端 — 请在 Model Hub 页配置服务器地址后重试'
          : 'No self-hosted backend connected — configure the server address on the Model Hub page first',
      )
      return
    }
    setTxBusy(true)
    setSsError('')
    setPitchDrafts({})
    const key = `${txFile.name}|${txFile.size}|${txFile.lastModified}`
    const res = await transcribeAudioFile(
      { file: txFile, instrument: txInstrument, idempotencyKey: key },
    )
    setTxBusy(false)
    if (!res) {
      setTxError(lang === 'zh' ? '提交失败 — 请确认后端可达' : 'submit failed — check backend reachability')
      return
    }
    setTxJobId(res.job_id)
    setTxStatus(res.status as TranscriptionJobStatus)
  }

  async function handleTranscribeCancel() {
    if (!txJobId) return
    const okFlag = await cancelTranscriptionJob(txJobId)
    if (okFlag) {
      stopTxPoll()
      setTxStatus('cancelled')
      setTxNotice(lang === 'zh' ? '任务已取消' : 'job cancelled')
    }
  }

  // 轮询: queued/running 时每 2.5s 查询一次
  useEffect(() => {
    if (!txJobId || (txStatus !== 'queued' && txStatus !== 'running')) return
    const id = window.setInterval(async () => {
      const job = await fetchTranscriptionJob(txJobId)
      if (!job) return
      setTxStatus(job.status)
      if (job.status === 'succeeded') {
        stopTxPoll()
        void loadTranscriptionResult(txJobId)
      } else if (job.status === 'failed' || job.status === 'dead_letter') {
        stopTxPoll()
        setTxError(job.error_message || 'worker failed')
      }
    }, 2500)
    txPollRef.current = id
    return () => window.clearInterval(id)
  }, [txJobId, txStatus])

  // --- Score Studio(B1→F): 音符表格编辑(本地草稿) + 导出(真实后端端点) ----------
  // 表格编辑走与谱面同一草稿会话(Undo/Redo 可撤销); "提交编辑"统一写回
  // 服务器覆盖层或本地乐谱。导出仍为 B1 服务端产物(导出=已提交态, 不含未提交草稿)。
  // Table edits go through the same draft session as the canvas; commitEdits
  // writes back to the overlay/local score. Exports remain B1 server artifacts.
  function commitPitchDraft(ev: ScoreEventTS) {
    const draft = pitchDrafts[ev.event_id]
    if (draft === undefined) return
    setPitchDrafts((prev) => {
      const next = { ...prev }
      delete next[ev.event_id]
      return next
    })
    if (ev.kind !== 'note' || ev.midi === null) return
    const midi = Number(draft)
    // 非法输入(空/非整数/越界/未变化)静默还原为当前草稿值, 不产生无效操作
    if (!Number.isInteger(midi) || midi < 0 || midi > 127 || midi === ev.midi) return
    applyOp(
      { type: 'setPitch', eventId: ev.event_id, midi },
      `Set pitch ${ev.pitch_name} → ${midiToNoteName(midi)}`,
    )
  }

  function handleNoteDelete(ev: ScoreEventTS) {
    applyOp({ type: 'deleteNote', eventId: ev.event_id }, `Deleted event ${ev.pitch_name ?? 'rest'}`)
  }

  function handleNoteAdd() {
    addEvent('note')
  }

  async function handleExportMidi() {
    if (!txJobId || txStatus !== 'succeeded') return
    setSsBusy(true)
    setSsError('')
    const bytes = await exportScoreStudioMidi(txJobId)
    setSsBusy(false)
    if (!bytes || bytes.length < 14 || String.fromCharCode(...bytes.slice(0, 4)) !== 'MThd') {
      setSsError(lang === 'zh' ? 'MIDI 导出失败 — 产物缺失或后端不可达' : 'MIDI export failed — artifact missing or backend unreachable')
      return
    }
    triggerFileDownload(`transcription_${txJobId.slice(0, 8)}.mid`, bytes, 'audio/midi')
  }

  async function handleExportMusicXml() {
    if (!txJobId || txStatus !== 'succeeded') return
    setSsBusy(true)
    setSsError('')
    const xml = await exportScoreStudioMusicXml(txJobId)
    setSsBusy(false)
    if (!xml || !xml.includes('<score-partwise')) {
      setSsError(lang === 'zh' ? 'MusicXML 导出失败 — 产物缺失或后端不可达' : 'MusicXML export failed — artifact missing or backend unreachable')
      return
    }
    triggerFileDownload(
      `transcription_${txJobId.slice(0, 8)}.musicxml`,
      xml,
      'application/vnd.recordare.musicxml+xml',
    )
  }

  async function handleSaveToLibrary() {
    await saveCurrentScoreToLibrary()
    setSaveToast(lang === 'zh' ? '已保存至本地琴谱库 (IndexedDB)' : 'Saved to Local Score Library (IndexedDB)')
    window.setTimeout(() => setSaveToast(''), 2500)
  }

  const allScores = useMemo(() => {
    const byId = new Map(BUILTIN_SCORES.map((s) => [s.id, s]))
    savedScores.forEach((s) => byId.set(s.id, s))
    return [...byId.values()]
  }, [savedScores])

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline-lg text-2xl text-on-surface sm:text-3xl">
            {lang === 'zh' ? '智能琴谱与 MusicIR 制谱工坊' : 'Smart Score & MusicIR Studio'}
          </h1>
          <p className="mt-1 text-sm text-on-surface-variant">
            {lang === 'zh'
              ? '支持音符/休止符交互编辑、Undo/Redo、小节循环、MusicXML & MIDI 双向导入导出、跨乐器改编与可撤销修复'
              : 'Interactive note/rest editing, Undo/Redo, measure loop, MusicXML & MIDI I/O, playability arrangement & undoable repair'}
          </p>
        </div>

        {/* Audio to Score / 音频转谱(V0.5-A) */}
        <div data-testid="audio-to-score-panel" className="studio-inset mt-4 rounded-lg border border-outline-variant/30 p-4">
          <div className="mb-3 flex items-center gap-2">
            <Icon name="music_note" className="text-[16px]" />
            <h3 className="text-xs font-semibold uppercase tracking-wide">
              {lang === 'zh' ? '音频转谱 · Basic Pitch' : 'Audio to Score · Basic Pitch'}
            </h3>
            <CapabilityTag status="backend_required" />
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <label className="btn-secondary cursor-pointer text-xs">
              <Icon name="upload_file" className="text-[16px]" />
              <span>{lang === 'zh' ? '选择音频 (WAV/FLAC/OGG)' : 'Choose audio (WAV/FLAC/OGG)'}</span>
              <input
                data-testid="audio-file-input"
                type="file"
                accept=".wav,.flac,.ogg"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0] ?? null
                  setTxFile(f)
                  setTxJobId('')
                  setTxStatus(null)
                  setTxError('')
                  setTxNotice('')
                  setSsError('')
                  setPitchDrafts({})
                  e.currentTarget.value = ''
                }}
              />
            </label>
            <select
              className="studio-input text-xs"
              value={txInstrument}
              onChange={(e) => setTxInstrument(e.target.value)}
            >
              <option value="auto">{lang === 'zh' ? '自动识别' : 'Auto'}</option>
              <option value="piano">{lang === 'zh' ? '钢琴' : 'Piano'}</option>
              <option value="violin">{lang === 'zh' ? '小提琴' : 'Violin'}</option>
              <option value="guitar">{lang === 'zh' ? '吉他' : 'Guitar'}</option>
            </select>
            <button
              type="button"
              data-testid="transcribe-submit"
              className="btn-primary text-xs disabled:opacity-40"
              disabled={!txFile || txBusy || txStatus === 'queued' || txStatus === 'running'}
              onClick={() => void handleTranscribeSubmit()}
            >
              <Icon name="magic_button" className="text-[16px]" />
              {lang === 'zh' ? '开始转谱' : 'Transcribe'}
            </button>
            {(txStatus === 'queued' || txStatus === 'running') && (
              <button
                type="button"
                data-testid="tx-cancel"
                className="btn-secondary text-xs"
                onClick={() => void handleTranscribeCancel()}
              >
                {lang === 'zh' ? '取消任务' : 'Cancel'}
              </button>
            )}
          </div>
          {txStatus && (
            <p data-testid="tx-status" className="mt-2 text-xs text-on-surface-variant">
              {lang === 'zh' ? '任务状态' : 'status'}: {txStatus}
              {txJobId ? ` · ${txJobId.slice(0, 8)}…` : ''}
            </p>
          )}
          {txError && <p className="mt-1 text-xs text-error">{txError}</p>}
          {txNotice && <p className="mt-1 text-xs text-secondary">{txNotice}</p>}
        </div>

        {/* R5-X 多模态输入: 图片→OMR / 钢琴音频→Transkun(真实异步任务)
            R5-X multimodal inputs: image→OMR / piano audio→Transkun (real async jobs) */}
        <div className="mt-4 grid w-full grid-cols-1 gap-3 xl:grid-cols-2">
          <OmrPanel disabled={!backendHealth} onLoaded={handlePipelineLoaded} />
          <PianoTranscribePanel disabled={!backendHealth} onLoaded={handlePipelineLoaded} />
        </div>

        <div className="flex flex-wrap gap-2">
          <label className="btn-secondary cursor-pointer text-xs">
            <Icon name="upload_file" className="text-[16px]" />
            <span>{lang === 'zh' ? '导入 XML / MIDI' : 'Import XML / MIDI'}</span>
            <input
              data-testid="ss-import-file"
              type="file"
              accept=".xml,.musicxml,.mid,.midi"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void handleImportFile(f)
                e.currentTarget.value = ''
              }}
            />
          </label>
          <button type="button" onClick={handleSaveToLibrary} className="btn-primary text-xs">
            <Icon name="save" className="text-[16px]" />
            <span>{lang === 'zh' ? '保存到曲谱库' : 'Save Score'}</span>
          </button>
          <button
            type="button"
            data-testid="ss-export-musicxml-local"
            onClick={() =>
              triggerFileDownload(
                `${activeScore.id}.musicxml`,
                musicirToMusicXML(activeScore),
                'application/vnd.recordare.musicxml+xml',
              )
            }
            className="btn-secondary text-xs"
          >
            <Icon name="download" className="text-[16px]" />
            <span>MusicXML</span>
          </button>
          <button
            type="button"
            data-testid="ss-export-midi-local"
            onClick={() =>
              triggerFileDownload(
                `${activeScore.id}.mid`,
                musicirToMidiBytes(activeScore),
                'audio/midi',
              )
            }
            className="btn-secondary text-xs"
          >
            <Icon name="download" className="text-[16px]" />
            <span>MIDI (.mid)</span>
          </button>
        </div>
      </header>

      {saveToast && (
        <div className="rounded-lg border border-primary-container/50 bg-primary-container/15 px-4 py-2 text-xs font-medium text-primary">
          {saveToast}
        </div>
      )}
      {importError && (
        <div className="rounded-lg border border-error-red/40 bg-error-red/10 px-4 py-2 text-xs text-error">
          {importError}
        </div>
      )}

      {/* Score Picker + Transport + Undo/Redo */}
      <div className="studio-surface flex flex-wrap items-center justify-between gap-3 rounded-xl p-4">
        <div className="flex flex-wrap items-center gap-2">
          {allScores.map((sc) => (
            <button
              key={sc.id}
              type="button"
              onClick={() => {
                stopPlayback()
                setActiveScore(sc)
                setArrReport(null)
              }}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                activeScore.id === sc.id
                  ? 'bg-primary-container text-on-primary-fixed'
                  : 'border border-outline-variant/50 text-silver-meta hover:text-on-surface'
              }`}
            >
              {sc.title}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" data-testid="ss-play-all" onClick={() => playScore(false)} className="btn-primary text-xs">
            <Icon name="play_arrow" fill className="text-[16px]" />
            <span>{lang === 'zh' ? '播放全曲' : 'Play All'}</span>
          </button>
          <button type="button" onClick={() => playScore(true)} className="btn-amber text-xs">
            <Icon name="repeat" className="text-[16px]" />
            <span>
              {lang === 'zh'
                ? `循环 M${loopStartMeasure}–M${loopEndMeasure}`
                : `Loop M${loopStartMeasure}–M${loopEndMeasure}`}
            </span>
          </button>
          <button type="button" data-testid="ss-stop" onClick={stopPlayback} className="btn-secondary text-xs">
            <Icon name="stop" className="text-[16px]" />
          </button>
          <button
            type="button"
            disabled={!canUndoScore}
            onClick={undoScore}
            className="btn-secondary text-xs disabled:opacity-40"
            title="Undo"
          >
            <Icon name="undo" className="text-[16px]" />
          </button>
          <button
            type="button"
            disabled={!canRedoScore}
            onClick={redoScore}
            className="btn-secondary text-xs disabled:opacity-40"
            title="Redo"
          >
            <Icon name="redo" className="text-[16px]" />
          </button>
        </div>
      </div>

      {/* Interactive Note & Measure Editor Toolbar */}
      <div className="studio-surface flex flex-wrap items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-on-surface">
            {lang === 'zh' ? '交互式编谱工具：' : 'Note Editor:'}
          </span>
          <button type="button" onClick={() => addEvent('note')} className="btn-secondary py-1 text-xs">
            <Icon name="add" className="text-[15px]" />
            <span>{lang === 'zh' ? '添加音符' : 'Add Note'}</span>
          </button>
          <button type="button" onClick={() => addEvent('rest')} className="btn-secondary py-1 text-xs">
            <span>{lang === 'zh' ? '+ 休止符' : '+ Rest'}</span>
          </button>
          <div className="mx-1 h-4 w-[1px] bg-outline-variant/60" />
          <button
            type="button"
            disabled={!selectedEvent || selectedEvent.kind !== 'note'}
            onClick={() => transposeSelected(1)}
            className="btn-secondary py-1 text-xs disabled:opacity-40"
          >
            +1 st (#)
          </button>
          <button
            type="button"
            disabled={!selectedEvent || selectedEvent.kind !== 'note'}
            onClick={() => transposeSelected(-1)}
            className="btn-secondary py-1 text-xs disabled:opacity-40"
          >
            -1 st (b)
          </button>
          {([0.5, 1, 2] as const).map((d) => (
            <button
              key={d}
              type="button"
              disabled={!selectedEvent}
              onClick={() => changeSelectedDuration(d)}
              className={`rounded-md border px-2 py-1 text-xs ${
                selectedEvent?.duration_beats === d
                  ? 'border-primary-container bg-primary-container/15 text-primary'
                  : 'border-outline-variant/60 text-silver-meta'
              }`}
            >
              {d === 0.5 ? '♪ 0.5' : d === 1 ? '♩ 1' : '𝅗𝅥 2'}
            </button>
          ))}
          {/* R5-X 声部编辑(draft 会话原语 setVoice; 服务器覆盖层词汇无 voice —
              提交到转录覆盖层时声部变更如实跳过, 本地版本完整持久化)
              R5-X voice editing (draft op setVoice); the server overlay NoteOp
              vocabulary has no voice op, so overlay commits skip it honestly
              (local versions persist voice fully). */}
          <label className="flex items-center gap-1.5" title={lang === 'zh' ? '声部(1..4; 本地版本持久化)' : 'voice (1..4; persisted in local versions)'}>
            <span>{lang === 'zh' ? '声部' : 'Voice'}</span>
            <select
              data-testid="ss-voice-select"
              className="studio-input w-14 rounded px-1.5 py-1 text-xs"
              value={selectedEvent?.voice ?? 1}
              disabled={!selectedEvent}
              onChange={(e) => {
                if (!selectedEvent) return
                applyOp(
                  { type: 'setVoice', eventId: selectedEvent.event_id, voice: Number(e.target.value) },
                  `Set voice v${selectedEvent.voice} → v${e.target.value}`,
                )
              }}
            >
              {[1, 2, 3, 4].map((v) => (
                <option key={v} value={v}>{`v${v}`}</option>
              ))}
            </select>
          </label>
          <button
            type="button"
            disabled={!selectedEvent || events.length <= 1}
            onClick={deleteSelected}
            className="rounded-md border border-error-red/40 px-2 py-1 text-xs text-error hover:bg-error-red/10 disabled:opacity-40"
          >
            <Icon name="delete" className="text-[14px]" />
          </button>
          <div className="mx-1 h-4 w-[1px] bg-outline-variant/60" />
          {/* F: 草稿撤销/重做(immutable 快照栈) / draft undo/redo (immutable snapshot stack) */}
          <button
            type="button"
            data-testid="ss-undo"
            disabled={!canUndo(session) || ssBusy}
            onClick={undoDraft}
            className="btn-secondary py-1 text-xs disabled:opacity-40"
            title={lang === 'zh' ? '撤销音符编辑(草稿)' : 'Undo note edits (draft)'}
          >
            <Icon name="undo" className="text-[15px]" />
          </button>
          <button
            type="button"
            data-testid="ss-redo"
            disabled={!canRedo(session) || ssBusy}
            onClick={redoDraft}
            className="btn-secondary py-1 text-xs disabled:opacity-40"
            title={lang === 'zh' ? '重做音符编辑(草稿)' : 'Redo note edits (draft)'}
          >
            <Icon name="redo" className="text-[15px]" />
          </button>
          <label className="flex items-center gap-1.5">
            <span>{lang === 'zh' ? 'onset(拍)' : 'onset (beats)'}</span>
            <input
              data-testid="ss-onset-input"
              type="number"
              min={0}
              step={0.25}
              value={addOnsetDraft}
              placeholder={String(tailOnset)}
              onChange={(e) => setAddOnsetDraft(e.target.value)}
              className="studio-input w-20 rounded px-2 py-1 text-xs tabular-metrics"
              aria-label={lang === 'zh' ? '新音符插入 onset(拍, 空=接续尾部)' : 'insert onset in beats (empty = append at tail)'}
            />
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-silver-meta">
          {/* F: 提交草稿 → 服务器覆盖层(转录任务)或本地乐谱 / commit draft edits */}
          <button
            type="button"
            data-testid="ss-commit"
            disabled={!dirty || ssBusy}
            onClick={() => void commitEdits()}
            className="btn-primary py-1 text-xs disabled:opacity-40"
            title={lang === 'zh' ? '提交草稿编辑(转录任务→覆盖层, 本地乐谱→新版本)' : 'Commit draft edits (transcription → overlay, local score → new version)'}
          >
            <Icon name="save" className="text-[15px]" />
            <span>
              {lang === 'zh' ? `提交编辑${dirty ? `(${events.length} 事件已改)` : ''}` : `Commit Edits${dirty ? ' (edited)' : ''}`}
            </span>
          </button>
          {/* F: 试听速度(独立于乐谱 tempo, 40..240) / audition tempo control */}
          <label className="flex items-center gap-1.5">
            <span>{lang === 'zh' ? '试听 BPM' : 'Audition BPM'}</span>
            <input
              data-testid="ss-tempo"
              type="number"
              min={40}
              max={240}
              value={ssTempo}
              onChange={(e) =>
                setSsTempo(Math.max(40, Math.min(240, Number(e.target.value) || 96)))
              }
              className="studio-input w-16 rounded px-2 py-1 text-xs tabular-metrics"
              aria-label={lang === 'zh' ? '试听速度 BPM' : 'audition tempo BPM'}
            />
          </label>
          <label className="flex items-center gap-1.5">
            <span>BPM</span>
            <input
              type="number"
              min={40}
              max={200}
              value={activeScore.tempo_bpm}
              onChange={(e) =>
                pushScoreVersion({
                  ...activeScore,
                  tempo_bpm: Math.max(40, Math.min(200, Number(e.target.value) || 96)),
                })
              }
              className="studio-input w-16 rounded px-2 py-1 text-xs"
            />
          </label>
          <label className="flex items-center gap-1.5">
            <span>{lang === 'zh' ? '循环小节' : 'Loop M'}</span>
            <input
              type="number"
              min={1}
              max={maxMeasure}
              value={loopStartMeasure}
              onChange={(e) => setLoopStartMeasure(Math.max(1, Number(e.target.value) || 1))}
              className="studio-input w-12 rounded px-1.5 py-1 text-xs"
            />
            <span>–</span>
            <input
              type="number"
              min={loopStartMeasure}
              max={maxMeasure}
              value={loopEndMeasure}
              onChange={(e) => setLoopEndMeasure(Math.max(loopStartMeasure, Number(e.target.value) || maxMeasure))}
              className="studio-input w-12 rounded px-1.5 py-1 text-xs"
            />
          </label>
        </div>
      </div>

      {/* Main Staff + TAB Canvas */}
      <div className="studio-surface rounded-xl p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-on-surface">
              {activeScore.title} — {part?.name}
            </h2>
            <p className="tabular-metrics text-xs text-silver-meta">
              {activeScore.time_signature.numerator}/{activeScore.time_signature.denominator} ·{' '}
              {activeScore.tempo_bpm} BPM · {events.length} events ·{' '}
              {selectedEvent
                ? `${lang === 'zh' ? '选中' : 'Selected'}: ${selectedEvent.pitch_name ?? 'Rest'} (M${selectedEvent.measure} · v${selectedEvent.voice})`
                : ''}
            </p>
            {/* R5-X 溯源标注: 结果来自哪条真实管线(引擎/任务号/耗时) — 无管线则不显示
                R5-X provenance: which real pipeline produced the loaded score */}
            {pipelineMeta && (
              <p data-testid="pipeline-meta" className="tabular-metrics mt-0.5 text-[11px] text-secondary">
                {lang === 'zh' ? '来源管线' : 'pipeline'}: {pipelineMeta.source}
                {pipelineMeta.engine ? ` (${pipelineMeta.engine})` : ''} · job {pipelineMeta.jobId.slice(0, 8)}…
                {pipelineMeta.durationSec !== null ? ` · ${pipelineMeta.durationSec}s` : ''}
                {pipelineMeta.nNotes !== null ? ` · ${pipelineMeta.nNotes} notes` : ''}
                {` · ${lang === 'zh' ? '置信度: 该引擎不提供逐音符置信度' : 'confidence: not provided by this engine'}`}
              </p>
            )}
          </div>
          <CapabilityTag status="tested" />
        </div>

        {/* F: ScoreCanvas 自绘五线谱(onset→x 映射 + 点击选音符 + ss-cursor 播放光标) */}
        <ScoreCanvas
          events={events}
          beatsPerMeasure={beatsPerMeasure}
          timeSignature={activeScore.time_signature}
          selectedId={selectedEventId}
          cursorOnset={cursorOnset}
          playingId={playingId}
          loopRange={{ startMeasure: loopStartMeasure, endMeasure: loopEndMeasure }}
          showTab={part?.instrument === 'guitar'}
          onSelectEvent={(ev) => {
            setSelectedEventId(ev.event_id)
            if (ev.kind === 'note' && ev.midi !== null) {
              studioSynth.playNote(ev.midi, 0.5, part?.instrument ?? 'violin', 0.72)
            }
          }}
        />
        {playNotice && (
          <p className="mt-2 text-xs text-amber-glow" role="status">
            {playNotice}
          </p>
        )}
        {commitMsg && (
          <p className="mt-1 text-xs text-secondary" role="status">
            {commitMsg}
          </p>
        )}

        {/* R5-X Piano Roll(自绘 SVG, 零新依赖) / self-drawn SVG piano roll */}
        <div className="mt-4">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-silver-meta">
            {lang === 'zh' ? 'Piano Roll(自绘 · 播放光标同步)' : 'Piano Roll (self-drawn · play-cursor synced)'}
          </h3>
          <PianoRoll
            events={events}
            beatsPerMeasure={beatsPerMeasure}
            cursorOnset={cursorOnset}
            selectedId={selectedEventId}
            playingId={playingId}
            suspiciousIds={suspiciousIds}
            onSelectEvent={(ev) => {
              setSelectedEventId(ev.event_id)
              if (ev.kind === 'note' && ev.midi !== null) {
                studioSynth.playNote(ev.midi, 0.5, part?.instrument ?? 'violin', 0.72)
              }
            }}
          />
        </div>
      </div>

      {/* Transcription Note Table (B1→F): draft-session edits + committed-state exports */}
      {txJobId && txStatus === 'succeeded' && (
        <div className="studio-surface rounded-xl p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-on-surface">
                {lang === 'zh' ? '转录结果音符表格' : 'Transcription Note Table'}
              </h3>
              <p className="tabular-metrics text-xs text-silver-meta">
                {lang === 'zh'
                  ? `任务 ${txJobId.slice(0, 8)}… · ${events.length} 个事件 · 编辑先入草稿(可撤销), 提交后写回后端覆盖层${dirty ? ' · 有未提交编辑' : ''}`
                  : `job ${txJobId.slice(0, 8)}… · ${events.length} events · edits land in the undoable draft; commit writes them to the backend overlay${dirty ? ' · uncommitted edits' : ''}`}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                data-testid="ss-note-add"
                className="btn-secondary py-1 text-xs disabled:opacity-40"
                disabled={ssBusy}
                onClick={handleNoteAdd}
              >
                <Icon name="add" className="text-[15px]" />
                <span>{lang === 'zh' ? '追加音符' : 'Add Note'}</span>
              </button>
              <button
                type="button"
                data-testid="ss-export-midi"
                className="btn-primary py-1 text-xs disabled:opacity-40"
                disabled={ssBusy}
                onClick={() => void handleExportMidi()}
              >
                <Icon name="download" className="text-[15px]" />
                <span>{lang === 'zh' ? '导出 MIDI' : 'Export MIDI'}</span>
              </button>
              <button
                type="button"
                data-testid="ss-export-musicxml"
                className="btn-primary py-1 text-xs disabled:opacity-40"
                disabled={ssBusy}
                onClick={() => void handleExportMusicXml()}
              >
                <Icon name="download" className="text-[15px]" />
                <span>{lang === 'zh' ? '导出 MusicXML' : 'Export MusicXML'}</span>
              </button>
            </div>
          </div>

          {ssError && (
            <div className="mb-3 rounded-lg border border-error-red/40 bg-error-red/10 px-3 py-2 text-xs text-error">
              {ssError}
            </div>
          )}

          <div className="studio-inset max-h-72 overflow-y-auto rounded-lg">
            <table data-testid="ss-note-table" className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-inherit text-silver-meta">
                <tr>
                  <th className="px-3 py-2 font-medium">#</th>
                  <th className="px-3 py-2 font-medium">{lang === 'zh' ? '音高 (MIDI)' : 'Pitch (MIDI)'}</th>
                  <th className="px-3 py-2 font-medium">{lang === 'zh' ? '音名' : 'Note'}</th>
                  <th className="px-3 py-2 font-medium">{lang === 'zh' ? '起拍 (beats)' : 'Onset (beats)'}</th>
                  <th className="px-3 py-2 font-medium">{lang === 'zh' ? '时值 (beats)' : 'Duration (beats)'}</th>
                  <th className="px-3 py-2 font-medium">{lang === 'zh' ? '小节' : 'Measure'}</th>
                  <th className="px-3 py-2 font-medium" title={lang === 'zh' ? '置信度: 当前引擎(Basic Pitch/Transkun/Audiveris)均不输出逐音符置信度' : 'confidence: none of the current engines emits per-note confidence'}>
                    {lang === 'zh' ? '置信度' : 'Conf.'}
                  </th>
                  <th className="px-3 py-2 font-medium">{lang === 'zh' ? '操作' : 'Actions'}</th>
                </tr>
              </thead>
              <tbody>
                {events.map((e, i) => (
                  <tr
                    key={e.event_id}
                    className="border-t border-outline-variant/30 hover:bg-primary-container/5"
                  >
                    <td className="tabular-metrics px-3 py-1.5 text-silver-meta">{i + 1}</td>
                    <td className="px-3 py-1.5">
                      {e.kind === 'note' && e.midi !== null ? (
                        <input
                          data-testid={`ss-note-pitch-${i + 1}`}
                          type="number"
                          min={0}
                          max={127}
                          step={1}
                          value={pitchDrafts[e.event_id] ?? String(e.midi)}
                          disabled={ssBusy}
                          onChange={(ev) =>
                            setPitchDrafts((prev) => ({ ...prev, [e.event_id]: ev.target.value }))
                          }
                          onBlur={() => commitPitchDraft(e)}
                          onKeyDown={(ev) => {
                            if (ev.key === 'Enter') {
                              ev.currentTarget.blur()
                            }
                          }}
                          className="studio-input w-16 rounded px-2 py-1 text-xs tabular-metrics"
                          aria-label={lang === 'zh' ? `第 ${i + 1} 个音符的 MIDI 音高` : `MIDI pitch of note ${i + 1}`}
                        />
                      ) : (
                        <span className="text-silver-meta">—</span>
                      )}
                    </td>
                    <td className="px-3 py-1.5 font-medium text-on-surface">
                      {e.pitch_name ?? (e.kind === 'rest' ? lang === 'zh' ? '休止' : 'Rest' : '')}
                    </td>
                    <td className="tabular-metrics px-3 py-1.5 tabular-nums text-on-surface-variant">
                      {e.onset_beats.toFixed(2)}
                    </td>
                    <td className="tabular-metrics px-3 py-1.5 tabular-nums text-on-surface-variant">
                      {e.duration_beats.toFixed(2)}
                    </td>
                    <td className="tabular-metrics px-3 py-1.5 text-silver-meta">M{e.measure}</td>
                    {/* 诚实标注: 引擎不提供置信度 → 显示 — 而非编造数字
                        Honest: engines provide no confidence → em dash, no fake numbers */}
                    <td className="px-3 py-1.5 text-silver-meta" title={lang === 'zh' ? '该引擎不提供逐音符置信度' : 'this engine provides no per-note confidence'}>—</td>
                    <td className="px-3 py-1.5">
                      <button
                        type="button"
                        data-testid={`ss-note-delete-${i + 1}`}
                        className="rounded-md border border-error-red/40 px-2 py-0.5 text-xs text-error hover:bg-error-red/10 disabled:opacity-40"
                        disabled={ssBusy}
                        onClick={() => handleNoteDelete(e)}
                        aria-label={lang === 'zh' ? `删除第 ${i + 1} 行` : `delete row ${i + 1}`}
                      >
                        <Icon name="delete" className="text-[14px]" />
                      </button>
                    </td>
                  </tr>
                ))}
                {events.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-3 py-4 text-center text-silver-meta">
                      {lang === 'zh' ? '无音符 — 可用“追加音符”添加' : 'No notes — use "Add Note" to append one'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Bottom 2-Column: Cross-Instrument Arrangement & Undoable Restoration */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div className="studio-surface rounded-xl p-5">
          <h3 className="text-sm font-semibold text-on-surface">
            {lang === 'zh' ? '跨乐器可演奏性改编与转换损失报告' : 'Cross-Instrument Playability Arranger'}
          </h3>
          <p className="mt-1 text-xs text-silver-meta">
            {lang === 'zh'
              ? '按物理音域折叠音符、生成小提琴弓法或吉他维特比 DP 指法，并明确提示超音域转换损失'
              : 'Folds out-of-range notes into physical compass, generates bowing or Guitar DP TAB, and reports conversion loss'}
          </p>

          <div className="mt-4 grid grid-cols-2 gap-3">
            <div>
              <label className="text-[11px] text-silver-meta">
                {lang === 'zh' ? '目标乐器' : 'Target Instrument'}
              </label>
              <select
                value={targetInstrument}
                onChange={(e) => setTargetInstrument(e.target.value as InstrumentKind)}
                className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
              >
                <option value="violin">Violin (G3–A6)</option>
                <option value="piano">Piano (A0–C8)</option>
                <option value="guitar">Guitar TAB (E2–B5)</option>
              </select>
            </div>
            <div>
              <label className="text-[11px] text-silver-meta">
                {lang === 'zh' ? '改编模式' : 'Arrangement Mode'}
              </label>
              <select
                value={arrMode}
                onChange={(e) => setArrMode(e.target.value as ArrangementMode)}
                className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
              >
                <option value="faithful">Faithful</option>
                <option value="beginner">Beginner</option>
                <option value="performance">Performance</option>
                <option value="ensemble">Ensemble</option>
              </select>
            </div>
          </div>

          <button type="button" onClick={runArrangement} className="btn-primary mt-4">
            <Icon name="auto_fix_high" className="text-[18px]" />
            <span>{lang === 'zh' ? '执行可演奏性改编' : 'Arrange with Playability Check'}</span>
          </button>

          {arrReport && (
            <div className="studio-inset mt-4 rounded-lg p-3.5 text-xs">
              <div className="flex items-center justify-between font-semibold text-primary">
                <span>
                  {lang === 'zh' ? '转换报告' : 'Conversion Report'} ({arrReport.target_instrument})
                </span>
                <span className="tabular-metrics">
                  {lang === 'zh' ? '可演奏度' : 'Playability'}: {arrReport.playability_score}/100
                </span>
              </div>
              <p className="mt-1 text-on-surface-variant">
                {lang === 'zh' ? arrReport.note_zh : arrReport.note_en}
              </p>
            </div>
          )}
        </div>

        {/* Undoable Score Restoration Auditor */}
        <div className="studio-surface rounded-xl p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-on-surface">
              {lang === 'zh' ? '残缺琴谱审计与可撤销修复' : 'Score Restoration & Audit'}
            </h3>
            <span className="tabular-metrics text-xs text-amber-glow">
              {repairs.length} {lang === 'zh' ? '个待审项' : 'candidates'}
            </span>
          </div>
          <p className="mt-1 text-xs text-silver-meta">
            {lang === 'zh'
              ? '自动检查小节拍数缺漏与超音域八度错位；每一步修复均支持 Undo / Redo（可切到 Damaged OMR 示例体验）'
              : 'Detects measure underflow and octave errors; every repair supports Undo / Redo (try the Damaged OMR sample)'}
          </p>

          {repairs.length === 0 ? (
            <div className="studio-inset mt-4 rounded-lg p-4 text-xs text-emerald-400">
              {lang === 'zh'
                ? '当前乐谱拍号与物理音域审计通过，未发现缺拍或越界音符。'
                : 'Audit passed: no measure underflow or out-of-range pitch errors detected.'}
            </div>
          ) : (
            <div className="mt-4 space-y-2.5">
              {repairs.map((cand) => (
                <div
                  key={cand.candidate_id}
                  className="studio-inset flex items-center justify-between gap-3 rounded-lg p-3"
                >
                  <div>
                    <div className="text-xs font-medium text-on-surface">
                      {lang === 'zh' ? cand.description_zh : cand.description_en}
                    </div>
                    <div className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
                      Confidence: {Math.round(cand.confidence * 100)}%
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => pushScoreVersion(applyRepairTS(activeScore, cand))}
                    className="btn-amber shrink-0 py-1.5 text-xs"
                  >
                    {lang === 'zh' ? '应用修复' : 'Apply'}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* R5-X 旗舰工作站扩展区: 纠错审计 / 渲染与编配 / 三版本 / Workspace */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* 识谱纠错入口(规则启发式) / suspicious-note correction entry */}
        <div className="studio-surface rounded-xl p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-on-surface">
              {lang === 'zh' ? '识谱纠错审计' : 'Score-Correction Audit'}
            </h3>
            <span className="tabular-metrics text-xs text-amber-glow">
              {suspicious.length} {lang === 'zh' ? '项可疑' : 'flagged'}
            </span>
          </div>
          <p className="mt-1 text-xs text-silver-meta">
            {lang === 'zh'
              ? '规则: 超音域 / 时值异常(<0.25 或 >8 拍) / 同刻同高重复。点击定位到音符后用编辑器修正。'
              : 'Rules: out-of-range / abnormal duration (<0.25 or >8 beats) / duplicate onset+pitch. Click to locate, fix in the editor.'}
          </p>
          <div className="mt-3">
            <SuspiciousNotesPanel
              suspicious={suspicious}
              zh={lang === 'zh'}
              onSelect={(eventId) => {
                setSelectedEventId(eventId)
                studioSynth.playNote(
                  events.find((e) => e.event_id === eventId)?.midi ?? 69,
                  0.4, part?.instrument ?? 'violin', 0.6)
              }}
            />
          </div>
        </div>

        {/* FluidSynth 真实渲染 + 服务器编配 / real render + server arrange */}
        <div className="studio-surface rounded-xl p-5">
          <h3 className="text-sm font-semibold text-on-surface">
            {lang === 'zh' ? 'FluidSynth 渲染与服务器编配' : 'FluidSynth Render & Server Arrange'}
          </h3>
          <p className="mt-1 text-xs text-silver-meta">
            {lang === 'zh'
              ? '渲染走后端 FluidSynth 离线引擎(确定性 WAV, 非实时; 尾音截断于 release)。编配调用 /api/v1/arrange 求解器(DP)。'
              : 'Rendering uses the backend FluidSynth offline engine (deterministic WAV, not real-time; tails truncated at release). Arrangement calls the /api/v1/arrange DP solver.'}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              data-testid="ss-render"
              className="btn-primary text-xs disabled:opacity-40"
              disabled={renderBusy || !backendHealth}
              onClick={() => void handleFluidRender()}
            >
              <Icon name="volume_up" className="text-[15px]" />
              {renderBusy ? (lang === 'zh' ? '渲染中…' : 'rendering…') : (lang === 'zh' ? 'FluidSynth 渲染 WAV' : 'Render WAV (FluidSynth)')}
            </button>
            {renderUrl && (
              <>
                <button type="button" data-testid="ss-render-download" className="btn-secondary text-xs"
                  onClick={downloadRender}>
                  <Icon name="download" className="text-[15px]" />
                  {lang === 'zh' ? '下载 WAV' : 'Download WAV'}
                </button>
                <audio data-testid="ss-render-audio" controls src={renderUrl} className="h-8" />
                <span className="tabular-metrics text-[11px] text-silver-meta">{renderSha}</span>
              </>
            )}
          </div>
          {renderError && <p data-testid="ss-render-error" className="mt-2 text-xs text-error">{renderError}</p>}
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="ss-arrange-server"
              className="btn-amber text-xs disabled:opacity-40"
              disabled={arrangeBusy || !backendHealth || events.length === 0}
              onClick={() => void handleServerArrange()}
            >
              <Icon name="graphic_eq" className="text-[15px]" />
              {arrangeBusy ? (lang === 'zh' ? '求解中…' : 'solving…') : (lang === 'zh' ? `服务器编配 → ${targetInstrument}` : `Arrange (server) → ${targetInstrument}`)}
            </button>
            <span className="text-[11px] text-silver-meta">
              {lang === 'zh' ? '结果折入单步撤销(草稿)' : 'result lands as one undoable draft step'}
            </span>
          </div>
          {arrangeError && <p data-testid="ss-arrange-error" className="mt-2 text-xs text-error">{arrangeError}</p>}
          {arrangeServer && (
            <div data-testid="ss-arrange-report" className="studio-inset mt-2 rounded-lg p-3 text-xs">
              <span className="font-medium text-primary">
                {arrangeServer.engine} · {arrangeServer.method} → {arrangeServer.target}
              </span>
              <p className="mt-0.5 tabular-metrics text-silver-meta">
                {arrangeServer.notes.length} notes ·{' '}
                {lang === 'zh' ? '不可演奏' : 'unplayable'}: {arrangeServer.nUnplayable}
                {arrangeServer.nUnplayable > 0
                  ? (lang === 'zh' ? '(保持原样, 未丢弃)' : '(kept as-is, never dropped)')
                  : ''}
              </p>
            </div>
          )}
        </div>

        {/* 三版本对照 / three-version compare */}
        <div className="studio-surface rounded-xl p-5">
          <h3 className="text-sm font-semibold text-on-surface">
            {lang === 'zh' ? '三版本对照' : 'Three-Version Compare'}
          </h3>
          <p className="mt-1 text-xs text-silver-meta">
            {lang === 'zh'
              ? '原始(引擎输出快照) / 增强(纠错提交) / 用户编辑(草稿) — 字段级 diff 计数。'
              : 'Original (engine snapshot) / enhanced (committed corrections) / user edits (draft) — field-level diff counts.'}
          </p>
          <div className="mt-3">
            <VersionComparePanel
              original={originalEvents}
              baseline={session?.baseline ?? events}
              current={events}
              zh={lang === 'zh'}
            />
          </div>
        </div>

        {/* Workspace 保存/重开 / workspace save & reopen */}
        <div className="studio-surface rounded-xl p-5">
          <WorkspacePanel
            title={activeScore.title}
            meta={{
              musicir: activeScore as unknown as Record<string, unknown>,
              tempo_bpm: activeScore.tempo_bpm,
              provenance: pipelineMeta
                ? { source: pipelineMeta.source, engine: pipelineMeta.engine, job_id: pipelineMeta.jobId }
                : { source: 'local' },
            }}
            onOpen={(meta, assetTitle) => {
              try {
                const { doc } = adaptBackendMusicIR(meta.musicir, assetTitle)
                stopPlayback()
                setActiveScore(doc)
                setOriginalEvents(eventsFromDoc(doc))
                setPipelineMeta(null)
                setTxError('')
              } catch (e) {
                console.warn('workspace reopen adapt failed', e)
                setTxError(lang === 'zh' ? '资产 MusicIR 校验失败 — 未载入' : 'asset MusicIR failed validation — not loaded')
              }
            }}
          />
        </div>
      </div>
    </div>
  )
}
