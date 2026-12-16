/**
 * AudioToolsPanel — 音频工具面板(V1.0 工作流 J)。
 *
 * 处理分工(如实标注, 不伪装) / Division of labor, labeled honestly:
 *  - 后端处理: 峰值归一化 → POST /api/v1/audiotools/normalize(上传文件,
 *    后端 DSP, 返回 PCM_16 WAV + X-Violinsense-Gain / -Peak-In / -Peak-Out
 *    响应头, 前端仅透传与展示对比)。
 *  - 本地处理: 淡入淡出(手写 PCM 线性增益包络) + 裁剪(复用
 *    lib/audioExport.ts trimAudioBuffer) — 纯浏览器完成, 音频不出本机。
 *  - 试听: AudioBufferSourceNode 实播处理前/后两份 buffer(本地)。
 *
 * 全部数据来自真实 API 或本地真实 PCM 处理, 无 Mock。
 */
import { useEffect, useRef, useState } from 'react'
import { Icon } from './Icon'
import { TransportBar } from './shell/TransportBar'
import { WaveformCanvas } from './shell/WaveformCanvas'
import { useI18n } from '../i18n'
import { getConfiguredApiBase } from '../data/api'
import { decodeBlobToAudioBuffer, encodeWavBlob, extractWaveformPeaks, trimAudioBuffer } from '../lib/audioExport'
import {
  AudiotoolsApiError,
  applyFades,
  normalizedFileName,
  normalizeAudio,
  type AudiotoolsNormalizeResult,
} from '../lib/audiotools'

/** 全通道峰值(本地真实计算, 用于展示与归一化前参考)。 */
function peakOf(buffer: AudioBuffer): number {
  let peak = 0
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const data = buffer.getChannelData(c)
    for (let i = 0; i < data.length; i++) {
      const v = Math.abs(data[i])
      if (v > peak) peak = v
    }
  }
  return peak
}

function toBlobUrlDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function localStem(name: string | null | undefined): string {
  const base = (name || 'audio').replace(/[\\/]/g, '_')
  const stem = base.includes('.') ? base.replace(/\.[^.]+$/, '') : base
  return stem || 'audio'
}

export function AudioToolsPanel() {
  const { lang } = useI18n()
  const zh = lang === 'zh'

  // 共享输入 / shared input
  const [file, setFile] = useState<File | null>(null)
  const [sourceBuffer, setSourceBuffer] = useState<AudioBuffer | null>(null)
  const [sourcePeak, setSourcePeak] = useState(0)
  const [decodeError, setDecodeError] = useState('')

  // 后端归一化 / backend normalization
  const [targetPeak, setTargetPeak] = useState('0.9')
  const [normLoading, setNormLoading] = useState(false)
  const [normError, setNormError] = useState('')
  const [normResult, setNormResult] = useState<AudiotoolsNormalizeResult | null>(null)
  // 跨源部署下 X-Violinsense-* 头可能不可读(需后端 expose_headers) —
  // 用返回 WAV 的本地实测峰值兜底(同一真实响应体, 非伪造)。
  // Cross-origin setups may hide X-Violinsense-* headers (needs backend
  // expose_headers) — fall back to peaks measured from the returned WAV
  // (same real response body, not fabricated).
  const [normLocal, setNormLocal] = useState<{ in: number; out: number; gain: number } | null>(null)

  // 本地淡入淡出/裁剪 / local fades + trim
  const [fadeIn, setFadeIn] = useState('0.5')
  const [fadeOut, setFadeOut] = useState('1')
  const [trimStart, setTrimStart] = useState('0')
  const [trimEnd, setTrimEnd] = useState('')
  const [localBusy, setLocalBusy] = useState(false)
  const [localError, setLocalError] = useState('')
  const [processedBuffer, setProcessedBuffer] = useState<AudioBuffer | null>(null)
  const [localSummary, setLocalSummary] = useState('')

  // 试听 / preview playback
  const [playing, setPlaying] = useState<'before' | 'after' | null>(null)
  const ctxRef = useRef<AudioContext | null>(null)
  const srcRef = useRef<AudioBufferSourceNode | null>(null)
  // 波形与走带: 峰值来自真实解码; 播放头 = AudioContext 真实时钟(非伪造进度)
  // Waveform & transport: real decoded peaks; playhead = real AudioContext clock
  const [peaks, setPeaks] = useState<number[]>([])
  const [playElapsed, setPlayElapsed] = useState<number | null>(null)
  const playClockRef = useRef<number | null>(null)
  const playTimerRef = useRef<number | null>(null)

  // 卸载清理: 停掉在播源并关闭 AudioContext, 避免泄漏
  // Unmount cleanup: stop the playing source and close the AudioContext.
  useEffect(() => {
    return () => {
      try {
        srcRef.current?.stop()
      } catch {
        // 已停止/未开始 — 忽略 / already stopped or never started
      }
      if (playTimerRef.current) window.clearInterval(playTimerRef.current)
      void ctxRef.current?.close()
    }
  }, [])

  function ensureCtx(): AudioContext {
    if (!ctxRef.current || ctxRef.current.state === 'closed') {
      ctxRef.current = new AudioContext()
    }
    if (ctxRef.current.state === 'suspended') void ctxRef.current.resume()
    return ctxRef.current
  }

  function stopPlayback(): void {
    try {
      srcRef.current?.stop()
    } catch {
      // 同上 / same as above
    }
    srcRef.current = null
    if (playTimerRef.current) window.clearInterval(playTimerRef.current)
    playTimerRef.current = null
    playClockRef.current = null
    setPlayElapsed(null)
    setPlaying(null)
  }

  function play(which: 'before' | 'after'): void {
    const buffer = which === 'before' ? sourceBuffer : processedBuffer
    if (!buffer) return
    stopPlayback()
    const ctx = ensureCtx()
    const src = ctx.createBufferSource()
    src.buffer = buffer
    src.onended = () => {
      if (srcRef.current === src) {
        srcRef.current = null
        if (playTimerRef.current) window.clearInterval(playTimerRef.current)
        playTimerRef.current = null
        playClockRef.current = null
        setPlayElapsed(null)
        setPlaying(null)
      }
    }
    src.connect(ctx.destination)
    src.start()
    srcRef.current = src
    setPlaying(which)
    // 走带时钟: 以 AudioContext 真实时钟驱动播放头(自然播放, 不做动画伪造)
    // Transport clock driven by the real AudioContext clock
    playClockRef.current = ctx.currentTime
    playTimerRef.current = window.setInterval(() => {
      if (playClockRef.current !== null && ctxRef.current) {
        setPlayElapsed(ctxRef.current.currentTime - playClockRef.current)
      }
    }, 100)
  }

  /** 选择文件: 立即本地解码(WebAudio decodeAudioData), 供本地处理与试听。 */
  async function handleFile(f: File | null): Promise<void> {
    setFile(f)
    setSourceBuffer(null)
    setProcessedBuffer(null)
    setLocalSummary('')
    setNormResult(null)
    setNormLocal(null)
    setNormError('')
    setLocalError('')
    setDecodeError('')
    setSourcePeak(0)
    setPeaks([])
    stopPlayback()
    if (!f) return
    try {
      // 本地真实解码: 失败(坏文件/浏览器不支持该容器)如实报错, 不回退假数据
      // Real local decode: failures surface honestly; no fake fallback data.
      const buffer = await decodeBlobToAudioBuffer(f)
      setSourceBuffer(buffer)
      setSourcePeak(peakOf(buffer))
      setPeaks(extractWaveformPeaks(buffer, 96))
    } catch (err) {
      setDecodeError(
        zh
          ? `本地解码失败(${(err as Error).message || '未知错误'})。`
          : `Local decode failed (${(err as Error).message || 'unknown'}).`,
      )
    }
  }

  /** 后端归一化: 真实上传, 峰值对比取自响应头。 */
  async function runNormalize(): Promise<void> {
    if (!file) return
    const tp = Number.parseFloat(targetPeak)
    if (!Number.isFinite(tp) || tp < 0.1 || tp > 1.0) {
      setNormError(
        zh ? '目标峰值须为 0.1–1.0 之间的数字。' : 'Target peak must be a number in 0.1–1.0.',
      )
      return
    }
    setNormLoading(true)
    setNormError('')
    setNormResult(null)
    try {
      const apiBase = getConfiguredApiBase()
      if (!apiBase) {
        throw new AudiotoolsApiError(
          0,
          zh
            ? '未配置后端地址 — 请到「模型中心与设置」填写 FastAPI 地址。'
            : 'No backend address configured — set your FastAPI URL in Model Hub.',
        )
      }
      const r = await normalizeAudio(file, tp, apiBase)
      setNormResult(r)
      // 兜底实测: 解码返回 WAV(16-bit PCM)并实测峰值 — 响应体本身真实,
      // 仅在响应头被 CORS 挡住时作为展示来源。
      // Fallback measurement: decode the returned WAV and measure its peak —
      // the body itself is real; used only when CORS hides the headers.
      try {
        const outBuf = await decodeBlobToAudioBuffer(r.blob)
        const outPeak = peakOf(outBuf)
        const inPeak = sourcePeak > 0 ? sourcePeak : peakOf(await decodeBlobToAudioBuffer(file))
        setNormLocal({
          in: inPeak,
          out: outPeak,
          gain: inPeak > 1e-9 ? outPeak / inPeak : 1,
        })
      } catch {
        setNormLocal(null)
      }
    } catch (err) {
      const status = err instanceof AudiotoolsApiError ? err.status : null
      setNormError(
        `${zh ? '归一化失败' : 'Normalization failed'}${status !== null && status !== 0 ? ` (HTTP ${status})` : ''}: ${
          (err as Error).message
        }`,
      )
    } finally {
      setNormLoading(false)
    }
  }

  /** 本地淡入淡出 + 裁剪: 参数本地校验, 手写 PCM 变换, 不上传任何数据。 */
  function applyLocalProcessing(): void {
    if (!sourceBuffer) return
    setLocalError('')
    const dur = sourceBuffer.duration
    const num = (s: string, label: string, min: number, max: number): number => {
      const v = Number.parseFloat(s)
      if (!Number.isFinite(v) || v < min || v > max) {
        throw new Error(
          zh ? `${label}须为 ${min}–${max} 之间的数字。` : `${label} must be a number in ${min}–${max}.`,
        )
      }
      return v
    }
    try {
      const fi = num(fadeIn, zh ? '淡入时长' : 'Fade-in', 0, dur)
      const fo = num(fadeOut, zh ? '淡出时长' : 'Fade-out', 0, dur)
      const s0 = num(trimStart, zh ? '裁剪起点' : 'Trim start', 0, dur)
      // 终点留空 = 到文件末尾 / empty end = end of file
      const s1 = trimEnd.trim() === '' ? dur : num(trimEnd, zh ? '裁剪终点' : 'Trim end', 0, dur)
      if (s1 <= s0) {
        throw new Error(zh ? '裁剪终点必须大于起点。' : 'Trim end must be greater than trim start.')
      }
      setLocalBusy(true)
      let out = sourceBuffer
      const trimmed = s0 > 0 || s1 < dur
      if (trimmed) out = trimAudioBuffer(out, s0, s1)
      if (fi > 0 || fo > 0) out = applyFades(out, { fadeInSec: fi, fadeOutSec: fo })
      setProcessedBuffer(out)
      setLocalSummary(
        zh
          ? `已生成本地处理结果: 时长 ${out.duration.toFixed(2)}s · 峰值 ${peakOf(out).toFixed(4)}${
              trimmed ? ` · 裁剪 ${s0.toFixed(2)}s–${s1.toFixed(2)}s` : ''
            } · 淡入 ${fi.toFixed(2)}s · 淡出 ${fo.toFixed(2)}s`
          : `Local result ready: duration ${out.duration.toFixed(2)}s · peak ${peakOf(out).toFixed(4)}${
              trimmed ? ` · trim ${s0.toFixed(2)}s–${s1.toFixed(2)}s` : ''
            } · fade-in ${fi.toFixed(2)}s · fade-out ${fo.toFixed(2)}s`,
      )
    } catch (err) {
      setProcessedBuffer(null)
      setLocalSummary('')
      setLocalError((err as Error).message)
    } finally {
      setLocalBusy(false)
    }
  }

  const noFile = !file
  const durText = sourceBuffer ? sourceBuffer.duration.toFixed(2) : '—'

  return (
    <section
      data-testid="at-panel"
      className="vs-panel mt-4"
      aria-label={zh ? '音频工具' : 'Audio tools'}
    >
      <div className="vs-panel-head">
        <span>
          {zh ? '音频工具 · 归一化与淡入淡出' : 'Audio Tools · Normalize & Fades'}
        </span>
        <span className="tabular-metrics text-[10px] text-silver-meta">POST /api/v1/audiotools/normalize</span>
      </div>
      <div className="p-4">
      {/* 共享文件输入: 一次选择, 供后端归一化与本地处理共同使用 */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <label className="btn-secondary cursor-pointer text-xs">
          <Icon name="upload_file" className="text-[16px]" />
          <span>{zh ? '选择音频 (WAV/FLAC/MP3)' : 'Choose audio (WAV/FLAC/MP3)'}</span>
          <input
            data-testid="at-file-input"
            type="file"
            accept=".wav,.flac,.mp3"
            className="hidden"
            onChange={(e) => {
              void handleFile(e.target.files?.[0] ?? null)
              e.currentTarget.value = ''
            }}
          />
        </label>
        {file && (
          <span data-testid="at-file-name" className="text-on-surface-variant">
            {file.name} · {durText}s · {(file.size / 1024 / 1024).toFixed(2)} MB
          </span>
        )}
      </div>
      {decodeError && (
        <p data-testid="at-decode-error" className="mt-1 text-xs text-error">
          {decodeError}
        </p>
      )}

      {/* 波形与走带: 真实解码峰值 + AudioContext 真实时钟播放头(点击波形跳播处理前) */}
      {/* Waveform + transport: real peaks, real-clock playhead (click seeks 'before') */}
      <div className="mt-3">
        <WaveformCanvas
          peaks={peaks}
          height={56}
          playheadRatio={
            playElapsed !== null && sourceBuffer && sourceBuffer.duration > 0
              ? Math.min(1, playElapsed / sourceBuffer.duration)
              : null
          }
          onSeekRatio={undefined}
          label={zh ? '源音频波形' : 'Source waveform'}
        />
        <div className="mt-2">
          <TransportBar
            playing={playing !== null}
            canPlay={Boolean(sourceBuffer)}
            onPlayPause={() => (playing !== null ? stopPlayback() : play('before'))}
            onStop={stopPlayback}
            timeSec={playElapsed}
            durationSec={sourceBuffer?.duration ?? null}
            label={zh ? '音频工具走带' : 'Audio tools transport'}
          />
        </div>
      </div>

      {/* ---- 后端处理: 峰值归一化(音频上传至自托管后端) ---- */}
      <div className="vs-well mt-3 p-3">
        <div className="mb-2 flex items-center gap-2">
          <Icon name="cloud_upload" className="text-[16px]" />
          <h4 className="vs-eyebrow">
            {zh ? '峰值归一化 · 后端处理(文件上传)' : 'Peak Normalize · Backend (file uploaded)'}
          </h4>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="flex items-center gap-1">
            <span className="text-on-surface-variant">{zh ? '目标峰值' : 'Target peak'}</span>
            <input
              data-testid="at-target-peak"
              className="studio-input w-20"
              type="number"
              min={0.1}
              max={1}
              step={0.01}
              value={targetPeak}
              onChange={(e) => setTargetPeak(e.target.value)}
            />
          </label>
          <button
            type="button"
            data-testid="at-normalize"
            className="btn-primary text-xs disabled:opacity-40"
            disabled={noFile || normLoading}
            onClick={() => void runNormalize()}
          >
            <Icon name="equalizer" className="text-[16px]" />
            {normLoading ? (zh ? '处理中…' : 'Processing…') : zh ? '归一化' : 'Normalize'}
          </button>
        </div>
        {normLoading && (
          <p data-testid="at-norm-loading" className="mt-2 inline-flex items-center gap-1.5 text-xs text-primary">
            <span className="vs-status-dot vs-status-dot-champagne" />
            {zh ? '上传并归一化中…' : 'Uploading and normalizing…'}
          </p>
        )}
        {normError && (
          <p data-testid="at-norm-error" className="mt-1 text-xs text-error">
            {normError}
          </p>
        )}
        {normResult && (
          <div className="mt-2 text-xs">
            <div data-testid="at-norm-peaks" className="flex flex-wrap gap-x-4 gap-y-1">
              <span>
                {zh ? '峰值(前)' : 'Peak (in)'}:{' '}
                {normResult.peakIn?.toFixed(6) ?? (zh ? '响应头不可读*' : 'headers unreadable*')}
              </span>
              <span>
                {zh ? '峰值(后)' : 'Peak (out)'}:{' '}
                {normResult.peakOut?.toFixed(6) ?? (zh ? '响应头不可读*' : 'headers unreadable*')}
              </span>
              <span>
                {zh ? '增益' : 'Gain'}: {normResult.gain !== null ? `×${normResult.gain.toFixed(6)}` : zh ? '×响应头不可读*' : '×headers unreadable*'}
              </span>
            </div>
            <div data-testid="at-norm-peaks-local" className="mt-1 text-on-surface-variant">
              {zh ? '本地实测(返回 WAV, 真实数据): ' : 'Measured locally (returned WAV, real data): '}
              {normLocal
                ? `${normLocal.in.toFixed(6)} → ${normLocal.out.toFixed(6)} · ×${normLocal.gain.toFixed(6)}`
                : zh ? '解码失败' : 'decode failed'}
            </div>
            {(normResult.peakIn === null || normResult.peakOut === null || normResult.gain === null) && (
              <p className="mt-1 text-[10px] text-secondary">
                {zh
                  ? '* 跨源部署下浏览器读不到 X-Violinsense-* 响应头(需后端 Access-Control-Expose-Headers); 以上本地实测值来自同一响应体的 WAV。'
                  : '* Browsers cannot read the X-Violinsense-* headers cross-origin (backend needs Access-Control-Expose-Headers); the local values above are measured from the same response body WAV.'}
              </p>
            )}
            <button
              type="button"
              data-testid="at-download"
              className="btn-secondary mt-2 text-xs"
              onClick={() => toBlobUrlDownload(normResult.blob, normalizedFileName(file?.name))}
            >
              <Icon name="download" className="text-[16px]" />
              {zh ? '下载归一化 WAV' : 'Download normalized WAV'}
            </button>
          </div>
        )}
      </div>

      {/* ---- 本地处理: 淡入淡出/裁剪(纯浏览器, 音频不出本机) ---- */}
      <div className="vs-well mt-3 p-3">
        <div className="mb-2 flex items-center gap-2">
          <Icon name="sliders" className="text-[16px]" />
          <h4 className="vs-eyebrow">
            {zh ? '淡入淡出与裁剪 · 本地处理(纯浏览器, 音频不出本机)' : 'Fades & Trim · Local (in-browser, audio never leaves this device)'}
          </h4>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="flex items-center gap-1">
            <span className="text-on-surface-variant">{zh ? '淡入(s)' : 'Fade-in (s)'}</span>
            <input
              data-testid="at-fade-in"
              className="studio-input w-16"
              type="number"
              min={0}
              step={0.1}
              value={fadeIn}
              onChange={(e) => setFadeIn(e.target.value)}
            />
          </label>
          <label className="flex items-center gap-1">
            <span className="text-on-surface-variant">{zh ? '淡出(s)' : 'Fade-out (s)'}</span>
            <input
              data-testid="at-fade-out"
              className="studio-input w-16"
              type="number"
              min={0}
              step={0.1}
              value={fadeOut}
              onChange={(e) => setFadeOut(e.target.value)}
            />
          </label>
          <label className="flex items-center gap-1">
            <span className="text-on-surface-variant">{zh ? '裁剪起(s)' : 'Trim start (s)'}</span>
            <input
              data-testid="at-trim-start"
              className="studio-input w-16"
              type="number"
              min={0}
              step={0.1}
              value={trimStart}
              onChange={(e) => setTrimStart(e.target.value)}
            />
          </label>
          <label className="flex items-center gap-1">
            <span className="text-on-surface-variant">
              {zh ? '裁剪终(s)' : 'Trim end (s)'}
            </span>
            <input
              data-testid="at-trim-end"
              className="studio-input w-16"
              type="number"
              min={0}
              step={0.1}
              placeholder={zh ? '留空=结尾' : 'empty=end'}
              value={trimEnd}
              onChange={(e) => setTrimEnd(e.target.value)}
            />
          </label>
          <button
            type="button"
            data-testid="at-local-apply"
            className="btn-primary text-xs disabled:opacity-40"
            disabled={!sourceBuffer || localBusy}
            onClick={applyLocalProcessing}
          >
            <Icon name="bolt" className="text-[16px]" />
            {zh ? '应用本地处理' : 'Apply local processing'}
          </button>
        </div>
        {localSummary && (
          <p data-testid="at-local-summary" className="mt-2 text-xs text-primary">
            {localSummary}
          </p>
        )}
        {localError && (
          <p data-testid="at-local-error" className="mt-1 text-xs text-error">
            {localError}
          </p>
        )}
        <button
          type="button"
          data-testid="at-local-download"
          className="btn-secondary mt-2 text-xs disabled:opacity-40"
          disabled={!processedBuffer}
          onClick={() => {
            if (!processedBuffer) return
            toBlobUrlDownload(encodeWavBlob(processedBuffer), `${localStem(file?.name)}-local.wav`)
          }}
        >
          <Icon name="download" className="text-[16px]" />
          {zh ? '下载本地处理 WAV' : 'Download local-processed WAV'}
        </button>
      </div>

      {/* ---- 试听: 处理前后 AudioBufferSourceNode 实播(本地) ---- */}
      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
        <span className="text-[11px] font-semibold uppercase tracking-wide text-on-surface-variant">
          {zh ? '试听' : 'Preview'}
        </span>
        <button
          type="button"
          data-testid="at-play-before"
          className="btn-secondary text-xs disabled:opacity-40"
          disabled={!sourceBuffer}
          onClick={() => play('before')}
        >
          <Icon name="play_arrow" className="text-[16px]" />
          {zh ? '处理前' : 'Before'}
        </button>
        <button
          type="button"
          data-testid="at-play-after"
          className="btn-secondary text-xs disabled:opacity-40"
          disabled={!processedBuffer}
          onClick={() => play('after')}
          title={zh && !processedBuffer ? '先应用本地处理' : undefined}
        >
          <Icon name="play_arrow" className="text-[16px]" />
          {zh ? '处理后' : 'After'}
        </button>
        <button
          type="button"
          data-testid="at-stop"
          className="btn-secondary text-xs disabled:opacity-40"
          disabled={playing === null}
          onClick={stopPlayback}
        >
          <Icon name="stop" className="text-[16px]" />
          {zh ? '停止' : 'Stop'}
        </button>
        {playing && (
          <span data-testid="at-playing" className="inline-flex items-center gap-1.5 text-primary">
            <span className="vs-status-dot vs-status-dot-live" />
            {playing === 'before' ? (zh ? '正在播放: 处理前' : 'Playing: before') : zh ? '正在播放: 处理后' : 'Playing: after'}
          </span>
        )}
      </div>
      </div>
    </section>
  )
}
