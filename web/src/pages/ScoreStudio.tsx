import { useEffect, useMemo, useRef, useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { useI18n } from '../i18n'
import { midiToNoteName, studioSynth } from '../lib/audioEngine'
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
  type ScoreEventTS,
} from '../lib/musicir'
import {
  cancelTranscriptionJob,
  exportScoreStudioMidi,
  exportScoreStudioMusicXml,
  fetchTranscriptionJob,
  fetchTranscriptionMidi,
  getConfiguredApiBase,
  transcribeAudioFile,
  updateScoreStudioNotes,
  type ScoreStudioNoteOp,
} from '../data/api'
import type { TranscriptionJobStatus } from '../data/types'
import { adaptBackendMusicIR, MusicIRAdaptError } from '../lib/transcribeAdapter'
import { useStudio } from '../lib/studioStore'

function staffY(midi: number): number {
  return Math.max(16, Math.min(118, 108 - (midi - 60) * 3.4))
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
  const [playingIdx, setPlayingIdx] = useState<number | null>(null)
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
  // Score Studio(B1) 音符表格状态: 服务器端编辑覆盖层 + 导出
  // Score Studio (B1) note-table state: server-side edit overlay + exports.
  const [ssBusy, setSsBusy] = useState(false)
  const [ssError, setSsError] = useState('')
  const [ssEdited, setSsEdited] = useState(false)
  const [pitchDrafts, setPitchDrafts] = useState<Record<string, string>>({})
  const txPollRef = useRef<number | null>(null)
  const timersRef = useRef<number[]>([])

  const part = activeScore.parts[0]
  const events = part?.events ?? []
  const maxMeasure = Math.max(1, ...events.map((e) => e.measure))
  const repairs = useMemo(() => detectRepairCandidatesTS(activeScore), [activeScore])
  const selectedEvent = events.find((e) => e.event_id === selectedEventId) ?? events[0] ?? null

  function stopPlayback() {
    timersRef.current.forEach((id) => window.clearTimeout(id))
    timersRef.current = []
    setPlayingIdx(null)
  }

  function playScore(useLoopRange = false) {
    stopPlayback()
    const secPerBeat = 60 / Math.max(40, activeScore.tempo_bpm)
    const filtered = useLoopRange
      ? events.filter((e) => e.measure >= loopStartMeasure && e.measure <= loopEndMeasure)
      : events
    if (!filtered.length) return
    const baseBeat = filtered[0].onset_beats

    filtered.forEach((ev) => {
      const globalIdx = events.findIndex((x) => x.event_id === ev.event_id)
      const delayMs = Math.max(0, (ev.onset_beats - baseBeat) * secPerBeat * 1000)
      const t = window.setTimeout(() => {
        setPlayingIdx(globalIdx)
        if (ev.kind === 'note' && ev.midi !== null) {
          studioSynth.playNote(
            ev.midi,
            Math.max(0.25, ev.duration_beats * secPerBeat * 0.95),
            part?.instrument ?? 'violin',
            0.7,
          )
        }
      }, delayMs)
      timersRef.current.push(t)
    })

    const lastEv = filtered[filtered.length - 1]
    const totalMs = (lastEv.onset_beats - baseBeat + lastEv.duration_beats) * secPerBeat * 1000 + 180
    timersRef.current.push(window.setTimeout(() => setPlayingIdx(null), totalMs))
  }

  function mutateEvents(updater: (prev: ScoreEventTS[]) => ScoreEventTS[], summary: string) {
    if (!part) return
    const nextEvents = updater(part.events.map((e) => ({ ...e })))
    pushScoreVersion({
      ...activeScore,
      parts: [{ ...part, events: nextEvents }],
      revisions: [
        ...activeScore.revisions,
        { timestamp: new Date().toLocaleTimeString(), summary },
      ],
    })
  }

  function addEvent(kind: 'note' | 'rest') {
    const last = events[events.length - 1]
    const nextOnset = last ? Number((last.onset_beats + last.duration_beats).toFixed(3)) : 0
    const beatsPerBar = activeScore.time_signature.numerator * (4 / activeScore.time_signature.denominator)
    const measure = Math.floor(nextOnset / beatsPerBar) + 1
    const midi = kind === 'note' ? (selectedEvent?.midi ?? 69) : null
    const newId = `ed_${Date.now().toString(36)}`
    mutateEvents(
      (prev) => [
        ...prev,
        {
          event_id: newId,
          kind,
          measure,
          onset_beats: nextOnset,
          duration_beats: 1,
          voice: 1,
          midi,
          pitch_name: midi !== null ? midiToNoteName(midi) : null,
        },
      ],
      kind === 'note' ? `Added note ${midiToNoteName(midi ?? 69)}` : 'Added 1-beat rest',
    )
    setSelectedEventId(newId)
    if (midi !== null) studioSynth.playNote(midi, 0.45, part?.instrument ?? 'violin', 0.65)
  }

  function transposeSelected(delta: number) {
    if (!selectedEvent || selectedEvent.kind !== 'note' || selectedEvent.midi === null) return
    const nextMidi = Math.max(36, Math.min(96, selectedEvent.midi + delta))
    studioSynth.playNote(nextMidi, 0.45, part?.instrument ?? 'violin', 0.7)
    mutateEvents(
      (prev) =>
        prev.map((e) =>
          e.event_id === selectedEvent.event_id
            ? { ...e, midi: nextMidi, pitch_name: midiToNoteName(nextMidi) }
            : e,
        ),
      `Transposed ${selectedEvent.pitch_name} → ${midiToNoteName(nextMidi)}`,
    )
  }

  function changeSelectedDuration(dur: number) {
    if (!selectedEvent) return
    mutateEvents(
      (prev) => {
        const updated = prev.map((e) =>
          e.event_id === selectedEvent.event_id ? { ...e, duration_beats: dur } : e,
        )
        // Re-pack onsets sequentially
        let cursor = 0
        const beatsPerBar = activeScore.time_signature.numerator * (4 / activeScore.time_signature.denominator)
        return updated.map((e) => {
          const item = {
            ...e,
            onset_beats: Number(cursor.toFixed(3)),
            measure: Math.floor(cursor / beatsPerBar) + 1,
          }
          cursor += e.duration_beats
          return item
        })
      },
      `Set duration to ${dur} beat(s)`,
    )
  }

  function deleteSelected() {
    if (!selectedEvent || events.length <= 1) return
    mutateEvents(
      (prev) => prev.filter((e) => e.event_id !== selectedEvent.event_id),
      `Deleted event ${selectedEvent.pitch_name ?? 'rest'}`,
    )
    setSelectedEventId(null)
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
    setTxNotice(lang === 'zh' ? '已载入(MIDI 解析路径)' : 'loaded (MIDI parse path)')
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
    setSsEdited(false)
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

  // --- Score Studio(B1): 音符表格编辑 + 导出(全部走真实后端端点) -------------
  // 服务端覆盖层编辑: PUT /score-studio/transcriptions/{id}/notes → 返回经校验
  // 的 MusicIR → 逐字段适配回本地乐谱(与转录载入同一条适配路径, 无本地缓存态)。
  async function applyScoreStudioOps(ops: ScoreStudioNoteOp[]) {
    if (!txJobId) return
    setSsBusy(true)
    setSsError('')
    const view = await updateScoreStudioNotes(txJobId, ops)
    setSsBusy(false)
    if (!view || !view.musicir) {
      setSsError(
        lang === 'zh'
          ? '编辑未保存 — 后端拒绝或不可达(需已成功的转录任务)'
          : 'edit not saved — backend rejected or unreachable (needs a succeeded transcription job)',
      )
      return
    }
    try {
      const { doc } = adaptBackendMusicIR(view.musicir, txJobId)
      setActiveScore(doc)
      setSsEdited(view.edited)
    } catch (e) {
      console.warn('edited musicir adapt failed', e)
      setSsError(lang === 'zh' ? '编辑结果适配失败' : 'failed to adapt edited result')
    }
  }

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
    // 非法输入(空/非整数/越界/未变化)静默还原为服务器当前值, 不发无效请求
    if (!Number.isInteger(midi) || midi < 0 || midi > 127 || midi === ev.midi) return
    void applyScoreStudioOps([{ op: 'set_pitch', event_id: ev.event_id, pitch: midi }])
  }

  function handleNoteDelete(ev: ScoreEventTS) {
    void applyScoreStudioOps([{ op: 'delete', event_id: ev.event_id }])
  }

  function handleNoteAdd() {
    const last = events[events.length - 1]
    const onset = last ? Number((last.onset_beats + last.duration_beats).toFixed(3)) : 0
    void applyScoreStudioOps([
      { op: 'add', pitch: selectedEvent?.midi ?? 69, onset_beats: onset, duration_beats: 1 },
    ])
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
                  setSsEdited(false)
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

        <div className="flex flex-wrap gap-2">
          <label className="btn-secondary cursor-pointer text-xs">
            <Icon name="upload_file" className="text-[16px]" />
            <span>{lang === 'zh' ? '导入 XML / MIDI' : 'Import XML / MIDI'}</span>
            <input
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
          <button type="button" onClick={() => playScore(false)} className="btn-primary text-xs">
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
          <button type="button" onClick={stopPlayback} className="btn-secondary text-xs">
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
          <button
            type="button"
            disabled={!selectedEvent || events.length <= 1}
            onClick={deleteSelected}
            className="rounded-md border border-error-red/40 px-2 py-1 text-xs text-error hover:bg-error-red/10 disabled:opacity-40"
          >
            <Icon name="delete" className="text-[14px]" />
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-silver-meta">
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
                ? `${lang === 'zh' ? '选中' : 'Selected'}: ${selectedEvent.pitch_name ?? 'Rest'} (M${selectedEvent.measure})`
                : ''}
            </p>
          </div>
          <CapabilityTag status="tested" />
        </div>

        <div className="studio-inset overflow-x-auto rounded-lg p-4">
          <svg
            data-testid="score-canvas"
            viewBox={`0 0 ${Math.max(760, events.length * 54 + 90)} ${part?.instrument === 'guitar' ? 230 : 145}`}
            className="h-auto w-full min-w-[700px]"
          >
            {/* 5 Staff lines */}
            {[0, 1, 2, 3, 4].map((l) => (
              <line
                key={l}
                x1="20"
                x2={Math.max(740, events.length * 54 + 70)}
                y1={36 + l * 13}
                y2={36 + l * 13}
                stroke="currentColor"
                strokeOpacity="0.22"
                strokeWidth="1"
              />
            ))}

            {/* Notes / Rests */}
            {events.map((e, i) => {
              const x = 60 + i * 52
              const isPlaying = playingIdx === i
              const isSelected = selectedEvent?.event_id === e.event_id
              const isNewBar = i > 0 && events[i - 1].measure !== e.measure
              const inLoop = e.measure >= loopStartMeasure && e.measure <= loopEndMeasure
              return (
                <g
                  key={e.event_id}
                  data-testid="note-event"
                  data-pitch={e.midi !== null ? String(e.midi) : undefined}
                  onClick={() => {
                    setSelectedEventId(e.event_id)
                    if (e.kind === 'note' && e.midi !== null) {
                      studioSynth.playNote(e.midi, 0.5, part?.instrument ?? 'violin', 0.72)
                    }
                  }}
                  className="cursor-pointer"
                >
                  {isNewBar && (
                    <line
                      x1={x - 24}
                      x2={x - 24}
                      y1="32"
                      y2="94"
                      stroke="currentColor"
                      strokeOpacity="0.3"
                      strokeWidth="1"
                    />
                  )}
                  {inLoop && (
                    <rect
                      x={x - 20}
                      y="18"
                      width="40"
                      height="88"
                      fill="#2ea89c"
                      fillOpacity={isSelected ? '0.16' : '0.04'}
                      rx="4"
                    />
                  )}
                  {e.kind === 'rest' || e.midi === null ? (
                    <text
                      x={x}
                      y="66"
                      textAnchor="middle"
                      fontSize="12"
                      fill={isSelected ? '#2ea89c' : '#b87333'}
                      fontWeight="700"
                    >
                      R({e.duration_beats})
                    </text>
                  ) : (
                    <>
                      <ellipse
                        cx={x}
                        cy={staffY(e.midi)}
                        rx="7.5"
                        ry="5.5"
                        fill={isPlaying ? '#2ea89c' : isSelected ? '#b87333' : 'currentColor'}
                      />
                      <line
                        x1={x + 6.5}
                        y1={staffY(e.midi)}
                        x2={x + 6.5}
                        y2={staffY(e.midi) - 26}
                        stroke={isPlaying ? '#2ea89c' : isSelected ? '#b87333' : 'currentColor'}
                        strokeWidth="1.5"
                      />
                      <text x={x} y="124" textAnchor="middle" fontSize="10" fill="currentColor" fillOpacity="0.72">
                        {e.pitch_name}
                      </text>
                      {e.bowing && (
                        <text x={x} y="24" textAnchor="middle" fontSize="10" fill="#b87333" fontWeight="700">
                          {e.bowing === 'down' ? '∏' : 'V'}
                        </text>
                      )}
                    </>
                  )}
                </g>
              )
            })}

            {/* Guitar 6-line TAB if arranged for guitar */}
            {part?.instrument === 'guitar' && (
              <g transform="translate(0, 146)">
                {[0, 1, 2, 3, 4, 5].map((s) => (
                  <line
                    key={s}
                    x1="20"
                    x2={Math.max(740, events.length * 54 + 70)}
                    y1={s * 13}
                    y2={s * 13}
                    stroke="currentColor"
                    strokeOpacity="0.22"
                    strokeWidth="1"
                  />
                ))}
                {events.map((e, i) => {
                  if (e.kind !== 'note' || !e.string_index || e.fret === undefined) return null
                  const x = 60 + i * 52
                  const y = (e.string_index - 1) * 13 + 4
                  return (
                    <g key={`tab_${e.event_id}`}>
                      <rect x={x - 9} y={y - 10} width="18" height="13" rx="3" fill="#b87333" fillOpacity="0.2" />
                      <text x={x} y={y} textAnchor="middle" fontSize="10.5" fill="#2ea89c" fontWeight="700">
                        {e.fret < 0 ? '!' : e.fret}
                      </text>
                    </g>
                  )
                })}
              </g>
            )}
          </svg>
        </div>
      </div>

      {/* Transcription Note Table (B1): server-side edit overlay + exports */}
      {txJobId && txStatus === 'succeeded' && (
        <div className="studio-surface rounded-xl p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-on-surface">
                {lang === 'zh' ? '转录结果音符表格' : 'Transcription Note Table'}
              </h3>
              <p className="tabular-metrics text-xs text-silver-meta">
                {lang === 'zh'
                  ? `任务 ${txJobId.slice(0, 8)}… · ${events.length} 个事件 · 编辑直接写回后端覆盖层${ssEdited ? ' · 已有编辑' : ''}`
                  : `job ${txJobId.slice(0, 8)}… · ${events.length} events · edits persist to the backend overlay${ssEdited ? ' · edited' : ''}`}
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
                    <td colSpan={7} className="px-3 py-4 text-center text-silver-meta">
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
    </div>
  )
}
