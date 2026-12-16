/**
 * 多模态输入流水线面板(R5 Agent X): OMR(乐谱图片 → Audiveris)与
 * 钢琴转录(音频 → Transkun)。共用同一异步任务轮询 Hook。
 *
 * 诚实契约:
 *  - 任务状态(排队/运行/完成/失败/取消)永远来自真实后端视图, 轮询 2s
 *  - 失败展示后端 error_message(含引擎 stderr 摘录) — 不美化不吞错
 *  - 多页 PDF: 后端显式 415 PENDING — 面板常驻标注该能力边界
 *  - 置信度: 引擎不提供 → 如实显示 confidenceNote, 不显示假百分数
 *
 * EN: multimodal input pipeline panels — OMR (sheet image → Audiveris) and
 * piano transcription (audio → Transkun), sharing one async-job polling hook.
 * Job status always comes from the real backend view; failures surface the
 * backend error verbatim; multi-page PDF is honestly labeled PENDING.
 */
import { useEffect, useRef, useState } from 'react'
import { CapabilityTag } from '../CapabilityTag'
import { Icon } from '../Icon'
import { useI18n } from '../../i18n'
import {
  cancelExtJob,
  fetchExtJob,
  fetchExtJobMusicIR,
  submitOmrJob,
  submitPianoTranscribeJob,
  type ExtJobView,
} from '../../lib/scoreStudioClient'

const POLL_MS = 2000

interface LoadedMeta {
  engine: string | null
  jobId: string
  durationSec: number | null
  nNotes: number | null
}

export interface PipelinePanelProps {
  disabled?: boolean
  /** 载入成功: 适配后的 doc 由调用方写入 studio store, meta 用于溯源标注。 */
  onLoaded: (musicir: unknown, meta: LoadedMeta) => void
}

/** 共用任务轮询 Hook(OMR / 钢琴转录同语义)。 */
function useExtJobPolling(jobId: string, onTerminal: (view: ExtJobView) => void) {
  const [view, setView] = useState<ExtJobView | null>(null)
  const pollRef = useRef<number | null>(null)
  useEffect(() => {
    if (!jobId) return
    let stopped = false
    const tick = async () => {
      const v = await fetchExtJob(jobId)
      if (!v || stopped) return
      setView(v)
      if (v.status !== 'queued' && v.status !== 'running') {
        stop()
        onTerminal(v)
      }
    }
    const stop = () => {
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
    void tick()
    pollRef.current = window.setInterval(() => void tick(), POLL_MS)
    return () => {
      stopped = true
      stop()
    }
    // onTerminal 由调用方用 useCallback 稳定; 此处故意只依赖 jobId
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId])
  return { view, setView, stopPolling: () => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current)
      pollRef.current = null
    }
  } }
}

/** OMR 面板: 乐谱图片 → Audiveris 真实识别(异步任务)。 */
export function OmrPanel({ disabled, onLoaded }: PipelinePanelProps) {
  const { lang } = useI18n()
  const zh = lang === 'zh'
  const [file, setFile] = useState<File | null>(null)
  const [jobId, setJobId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const onTerminalRef = useRef<(v: ExtJobView) => void>(() => undefined)
  onTerminalRef.current = (v: ExtJobView) => {
    if (v.status === 'succeeded') {
      void (async () => {
        const musicir = await fetchExtJobMusicIR(v.jobId)
        if (!musicir) {
          setError(zh ? '产物缺失(musicir)' : 'musicir artifact missing')
          return
        }
        onLoaded(musicir, {
          engine: v.engine, jobId: v.jobId, durationSec: v.durationSec, nNotes: v.nNotes,
        })
      })()
    } else if (v.status === 'failed' || v.status === 'dead_letter') {
      setError(v.errorMessage || 'worker failed')
    }
  }
  const { view, stopPolling } = useExtJobPolling(jobId, (v) => onTerminalRef.current(v))

  async function submit() {
    if (!file) return
    setError('')
    setNotice('')
    setBusy(true)
    const key = `omr|${file.name}|${file.size}|${file.lastModified}`
    const res = await submitOmrJob(file, key, (msg) => setError(msg))
    setBusy(false)
    if (!res) return
    setJobId(res.jobId)
    setNotice(res.honestNotice)
  }

  async function cancel() {
    if (!jobId) return
    const ok = await cancelExtJob(jobId)
    if (ok) {
      stopPolling()
      setNotice(zh ? '任务已取消' : 'job cancelled')
    } else {
      setError(zh ? '取消失败(任务可能已终态)' : 'cancel failed (job may be terminal)')
    }
  }

  return (
    <div data-testid="omr-panel" className="studio-inset rounded-lg border border-outline-variant/30 p-4">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Icon name="image_search" className="text-[16px]" />
        <h3 className="text-xs font-semibold uppercase tracking-wide">
          {zh ? '乐谱图片识别 · Audiveris OMR' : 'Sheet Image → Score · Audiveris OMR'}
        </h3>
        <CapabilityTag status="backend_required" />
        <span className="rounded border border-white/20 bg-white/[0.04] px-2 py-0.5 text-[11px] text-on-surface-variant">
          {zh ? '多页 PDF: PENDING(本轮仅单页 PNG/JPG)' : 'multi-page PDF: PENDING (single-page PNG/JPG only)'}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <label className="btn-secondary cursor-pointer text-xs">
          <Icon name="upload_file" className="text-[16px]" />
          <span>{zh ? '选择图片 (PNG/JPG)' : 'Choose image (PNG/JPG)'}</span>
          <input
            data-testid="omr-input"
            type="file"
            accept=".png,.jpg,.jpeg"
            disabled={disabled}
            className="hidden"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null)
              setError('')
              e.currentTarget.value = ''
            }}
          />
        </label>
        <button
          type="button"
          data-testid="omr-submit"
          className="btn-primary text-xs disabled:opacity-40"
          disabled={!file || busy || disabled || view?.status === 'queued' || view?.status === 'running'}
          onClick={() => void submit()}
        >
          <Icon name="center_focus_strong" className="text-[16px]" />
          {zh ? '开始识谱' : 'Recognize'}
        </button>
        {(view?.status === 'queued' || view?.status === 'running') && (
          <button type="button" data-testid="omr-cancel" className="btn-secondary text-xs"
            onClick={() => void cancel()}>
            {zh ? '取消任务' : 'Cancel'}
          </button>
        )}
      </div>
      {view && (
        <p data-testid="omr-status" className="mt-2 text-xs text-on-surface-variant">
          {zh ? '任务状态' : 'status'}: {view.status}
          {view.engine ? ` · ${view.engine}` : ''}
          {view.durationSec !== null ? ` · ${view.durationSec}s` : ''}
          {view.nNotes !== null ? ` · ${view.nNotes} notes` : ''}
          {jobId ? ` · ${jobId.slice(0, 8)}…` : ''}
          {' · '}
          {zh ? '置信度' : 'confidence'}: {view.confidence !== null ? view.confidence : (zh ? '该引擎不提供' : 'not provided by this engine')}
        </p>
      )}
      {error && <p data-testid="omr-error" className="mt-1 text-xs text-error">{error}</p>}
      {notice && <p className="mt-1 text-xs text-secondary">{notice}</p>}
    </div>
  )
}

/** 钢琴转录面板: 音频(MP3/WAV) → Transkun 真实推理(异步任务)。 */
export function PianoTranscribePanel({ disabled, onLoaded }: PipelinePanelProps) {
  const { lang } = useI18n()
  const zh = lang === 'zh'
  const [file, setFile] = useState<File | null>(null)
  const [jobId, setJobId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const onTerminalRef = useRef<(v: ExtJobView) => void>(() => undefined)
  onTerminalRef.current = (v: ExtJobView) => {
    if (v.status === 'succeeded') {
      void (async () => {
        const musicir = await fetchExtJobMusicIR(v.jobId)
        if (!musicir) {
          setError(zh ? '产物缺失(musicir)' : 'musicir artifact missing')
          return
        }
        onLoaded(musicir, {
          engine: v.engine, jobId: v.jobId, durationSec: v.durationSec, nNotes: v.nNotes,
        })
      })()
    } else if (v.status === 'failed' || v.status === 'dead_letter') {
      setError(v.errorMessage || 'worker failed')
    }
  }
  const { view, stopPolling } = useExtJobPolling(jobId, (v) => onTerminalRef.current(v))

  async function submit() {
    if (!file) return
    setError('')
    setNotice('')
    setBusy(true)
    const key = `pt|${file.name}|${file.size}|${file.lastModified}`
    const res = await submitPianoTranscribeJob(file, key, (msg) => setError(msg))
    setBusy(false)
    if (!res) return
    setJobId(res.jobId)
    setNotice(res.honestNotice)
  }

  async function cancel() {
    if (!jobId) return
    const ok = await cancelExtJob(jobId)
    if (ok) {
      stopPolling()
      setNotice(zh ? '任务已取消' : 'job cancelled')
    } else {
      setError(zh ? '取消失败(任务可能已终态)' : 'cancel failed (job may be terminal)')
    }
  }

  return (
    <div data-testid="pt-panel" className="studio-inset rounded-lg border border-outline-variant/30 p-4">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Icon name="piano" className="text-[16px]" />
        <h3 className="text-xs font-semibold uppercase tracking-wide">
          {zh ? '钢琴音频转录 · Transkun' : 'Piano Audio → Score · Transkun'}
        </h3>
        <CapabilityTag status="backend_required" />
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <label className="btn-secondary cursor-pointer text-xs">
          <Icon name="upload_file" className="text-[16px]" />
          <span>{zh ? '选择音频 (MP3/WAV)' : 'Choose audio (MP3/WAV)'}</span>
          <input
            data-testid="pt-input"
            type="file"
            accept=".mp3,.wav"
            disabled={disabled}
            className="hidden"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null)
              setError('')
              e.currentTarget.value = ''
            }}
          />
        </label>
        <button
          type="button"
          data-testid="pt-submit"
          className="btn-primary text-xs disabled:opacity-40"
          disabled={!file || busy || disabled || view?.status === 'queued' || view?.status === 'running'}
          onClick={() => void submit()}
        >
          <Icon name="magic_button" className="text-[16px]" />
          {zh ? '开始钢琴转录' : 'Transcribe Piano'}
        </button>
        {(view?.status === 'queued' || view?.status === 'running') && (
          <button type="button" data-testid="pt-cancel" className="btn-secondary text-xs"
            onClick={() => void cancel()}>
            {zh ? '取消任务' : 'Cancel'}
          </button>
        )}
      </div>
      {view && (
        <p data-testid="pt-status" className="mt-2 text-xs text-on-surface-variant">
          {zh ? '任务状态' : 'status'}: {view.status}
          {view.engine ? ` · ${view.engine}` : ''}
          {view.durationSec !== null ? ` · ${view.durationSec}s` : ''}
          {view.nNotes !== null ? ` · ${view.nNotes} notes` : ''}
          {jobId ? ` · ${jobId.slice(0, 8)}…` : ''}
          {' · '}
          {zh ? '置信度' : 'confidence'}: {view.confidence !== null ? view.confidence : (zh ? '该引擎不提供' : 'not provided by this engine')}
        </p>
      )}
      {error && <p data-testid="pt-error" className="mt-1 text-xs text-error">{error}</p>}
      {notice && <p className="mt-1 text-xs text-secondary">{notice}</p>}
    </div>
  )
}
