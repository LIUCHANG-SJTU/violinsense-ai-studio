/**
 * InstrumentDoctor 页面(V1.0 工作流 J)。
 *
 * V1.0 Q(Phase 2 视觉重构): 仪器面板语域换装 — vs-panel/vs-panel-head、
 * 指标卡改缝式 vs-readout 十联条、调音量表色区改硬切五段实底(去 CSS 渐变, §2.4)、
 * 衰减包络曲线金色改测量青(§2.3 金不进数据)、canvas 改 vs-well、
 * 分析中提示去 animate-pulse 改状态点; 全部 data-testid/上传/分析/解码逻辑零改动。
 *
 * 数据来源(全部真实, 禁 Mock) / Data sources, all real:
 *  - 声学指标(RMS/峰值/噪声底/SNR/过零率/谱质心/调音音分/衰减包络):
 *    POST /api/v1/audiotools/analyze(自托管后端, 引擎
 *    engines/audiotools/analysis.py, 契约 docs/API_CONTRACT.md §6)。
 *  - 波形图: 上传文件本地 WebAudio decodeAudioData 解码后逐列 min/max
 *    绘制 — 纯浏览器, 不依赖后端(后端不可达时波形仍可显示)。
 *  - 调音指针/色条: 由 analyze 返回的 tuning.deviation_cents 驱动。
 *
 * 诚实边界 / Honest limits:
 *  - 免责声明随页面常驻: 声学测量与异常提示, 非实体乐器故障诊断
 *    (与后端响应中的 disclaimer 字段同义, 不得移除)。
 *  - 指标 null(SNR/谱质心/调音)时如实显示不可测, 不伪造数值。
 *  - 调音估计基于 FFT 自相关, 谐音丰富/复调输入可能出八度错(后端已声明)。
 */
import { useEffect, useRef, useState } from 'react'
import { Icon } from '../components/Icon'
import { AudioToolsPanel } from '../components/AudioToolsPanel'
import { useI18n } from '../i18n'
import { getConfiguredApiBase } from '../data/api'
import { decodeBlobToAudioBuffer } from '../lib/audioExport'
import {
  AudiotoolsApiError,
  analyzeAudio,
  type AudiotoolsAnalyzeResult,
} from '../lib/audiotools'

/** 读取主题 CSS 变量(canvas 不识别 Tailwind 类名), 缺省回退浅色值。 */
function cssVar(name: string, fallback: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return value || fallback
}

/**
 * 波形绘制: 全通道逐列 min/max 包络(canvas 1 列 ≈ 1 CSS 像素), DPR 适配。
 * Waveform: per-column min/max envelope across all channels, DPR-aware.
 */
function drawWaveform(canvas: HTMLCanvasElement, buffer: AudioBuffer): void {
  const dpr = window.devicePixelRatio || 1
  const w = canvas.clientWidth
  const h = canvas.clientHeight
  if (w < 2 || h < 2) return
  canvas.width = Math.max(1, Math.round(w * dpr))
  canvas.height = Math.max(1, Math.round(h * dpr))
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)

  // 中线 / zero line
  const mid = h / 2
  ctx.strokeStyle = cssVar('--vs-border-strong', 'rgba(128,128,128,0.4)')
  ctx.lineWidth = 1
  ctx.beginPath()
  ctx.moveTo(0, mid)
  ctx.lineTo(w, mid)
  ctx.stroke()

  const cols = Math.max(1, Math.floor(w))
  const n = buffer.length
  const per = n / cols
  const half = h / 2 - 2
  ctx.strokeStyle = cssVar('--vs-teal', '#49bfb3')
  ctx.lineWidth = 1
  ctx.beginPath()
  for (let col = 0; col < cols; col++) {
    const start = Math.floor(col * per)
    const end = Math.min(n, Math.max(start + 1, Math.floor((col + 1) * per)))
    let lo = 1
    let hi = -1
    for (let c = 0; c < buffer.numberOfChannels; c++) {
      const data = buffer.getChannelData(c)
      for (let i = start; i < end; i++) {
        const v = data[i]
        if (v < lo) lo = v
        if (v > hi) hi = v
      }
    }
    if (lo > hi) {
      lo = 0
      hi = 0
    }
    const x = col + 0.5
    ctx.moveTo(x, mid - hi * half)
    ctx.lineTo(x, mid - lo * half)
  }
  ctx.stroke()
}

/**
 * 衰减包络绘制: 后端 decay.times_sec / rms → 时间轴线性包络曲线
 * (RMS 归一化到窗口峰值; 数据来自真实后端响应, 本地只做投影)。
 * Decay envelope: backend times/rms projected onto the canvas (y normalized
 * to the envelope peak); the curve itself is untouched backend data.
 */
function drawDecay(canvas: HTMLCanvasElement, times: number[], rms: number[]): void {
  const dpr = window.devicePixelRatio || 1
  const w = canvas.clientWidth
  const h = canvas.clientHeight
  if (w < 2 || h < 2) return
  canvas.width = Math.max(1, Math.round(w * dpr))
  canvas.height = Math.max(1, Math.round(h * dpr))
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)

  const count = Math.min(times.length, rms.length)
  if (count < 2) return // 点数不足(短音频单窗)→ 交由文字说明, 不画伪曲线
  let peak = 0
  for (let i = 0; i < count; i++) if (rms[i] > peak) peak = rms[i]
  if (peak <= 0) return
  const t0 = times[0]
  const t1 = Math.max(times[count - 1], t0 + 1e-9)

  const pad = 4
  const usableH = h - pad * 2
  ctx.beginPath()
  for (let i = 0; i < count; i++) {
    const x = pad + ((times[i] - t0) / (t1 - t0)) * (w - pad * 2)
    const y = h - pad - (rms[i] / peak) * usableH
    if (i === 0) ctx.moveTo(x, y)
    else ctx.lineTo(x, y)
  }
  // 数据曲线用测量青 (§2.4: 青 = 被测量的数; §2.3: 金不进数据)
  // Data curves use measurement teal — gold never colors data
  ctx.strokeStyle = cssVar('--vs-teal', '#84B7B5')
  ctx.lineWidth = 1.5
  ctx.stroke()
}

/** 调音结论(±5 音分实用容差; 超过 ±25 音分视为明显跑偏)。 */
function tuningVerdict(cents: number): { tone: 'ok' | 'warn' | 'bad'; zh: string; en: string } {
  if (Math.abs(cents) <= 5) {
    return { tone: 'ok', zh: '在准', en: 'In tune' }
  }
  const away = Math.abs(cents) > 25
  if (cents > 0) {
    return {
      tone: away ? 'bad' : 'warn',
      zh: `偏高 +${cents.toFixed(1)} 音分`,
      en: `Sharp +${cents.toFixed(1)} cents`,
    }
  }
  return {
    tone: away ? 'bad' : 'warn',
    zh: `偏低 −${Math.abs(cents).toFixed(1)} 音分`,
    en: `Flat −${Math.abs(cents).toFixed(1)} cents`,
  }
}

const VERDICT_TONE_CLASS: Record<'ok' | 'warn' | 'bad', string> = {
  ok: 'text-emerald-400',
  warn: 'text-secondary',
  bad: 'text-error',
}

function MetricCard({
  testid,
  label,
  value,
  hint,
}: {
  testid: string
  label: string
  value: string
  hint?: string
}) {
  return (
    // 读数三件套 (DESIGN.md §5 vs-readout): label / mono tabular value / unit-hint
    // Readout triad: label over mono tabular value with a step-down hint
    <div
      data-testid={testid}
      className="vs-readout px-3 py-2.5"
    >
      <span className="vs-readout-label">{label}</span>
      <div className="tabular-metrics mt-1 break-words text-sm font-medium text-on-surface">{value}</div>
      {hint && <div className="vs-readout-unit mt-0.5">{hint}</div>}
    </div>
  )
}

export function InstrumentDoctor() {
  const { lang } = useI18n()
  const zh = lang === 'zh'

  const [file, setFile] = useState<File | null>(null)
  const [buffer, setBuffer] = useState<AudioBuffer | null>(null)
  const [decodeError, setDecodeError] = useState('')
  const [refHz, setRefHz] = useState('440')
  const [refError, setRefError] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [errorStatus, setErrorStatus] = useState<number | null>(null)
  const [result, setResult] = useState<AudiotoolsAnalyzeResult | null>(null)

  const waveRef = useRef<HTMLCanvasElement | null>(null)
  const decayRef = useRef<HTMLCanvasElement | null>(null)

  // 波形: buffer 变化或窗口尺寸变化时用本地解码数据重绘
  useEffect(() => {
    if (!buffer || !waveRef.current) return
    const draw = () => {
      if (waveRef.current) drawWaveform(waveRef.current, buffer)
    }
    draw()
    window.addEventListener('resize', draw)
    return () => window.removeEventListener('resize', draw)
  }, [buffer])

  // 衰减包络: 后端 decay 数据投影重绘
  useEffect(() => {
    if (!result || !decayRef.current) return
    const draw = () => {
      if (decayRef.current) drawDecay(decayRef.current, result.decay.times_sec, result.decay.rms)
    }
    draw()
    window.addEventListener('resize', draw)
    return () => window.removeEventListener('resize', draw)
  }, [result])

  /** 真实后端分析: ref_hz 本地预校验(20–20000, 与后端 422 范围一致)。 */
  async function runAnalyze(target: File | null): Promise<void> {
    if (!target) return
    const ref = Number.parseFloat(refHz)
    if (!Number.isFinite(ref) || ref < 20 || ref > 20000) {
      setRefError(zh ? '参考频率须为 20–20000 Hz 的数字。' : 'Reference frequency must be 20–20000 Hz.')
      return
    }
    setRefError('')
    setLoading(true)
    setError('')
    setErrorStatus(null)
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
      setResult(await analyzeAudio(target, ref, apiBase))
    } catch (err) {
      setResult(null)
      const status = err instanceof AudiotoolsApiError ? err.status : null
      setErrorStatus(status !== null && status !== 0 ? status : null)
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  /** 选择文件: 本地解码(波形)与后端分析(指标)相互独立, 各自如实报错。 */
  async function pickFile(f: File | null): Promise<void> {
    setFile(f)
    setBuffer(null)
    setDecodeError('')
    setResult(null)
    setError('')
    setErrorStatus(null)
    if (!f) return
    try {
      setBuffer(await decodeBlobToAudioBuffer(f))
    } catch (err) {
      setDecodeError(
        zh
          ? `本地波形解码失败(${(err as Error).message || '未知错误'})。`
          : `Local waveform decode failed (${(err as Error).message || 'unknown'}).`,
      )
    }
    void runAnalyze(f)
  }

  const cents = result && result.tuning.deviation_cents !== null ? result.tuning.deviation_cents : null
  const verdict = cents !== null ? tuningVerdict(cents) : null
  const meterPos = cents === null ? null : ((Math.max(-50, Math.min(50, cents)) + 50) / 100) * 100
  const meterClamped = cents !== null && Math.abs(cents) > 50

  const num = (v: number | null | undefined, digits = 4, unit = ''): string =>
    v === null || v === undefined || !Number.isFinite(v) ? '—' : `${v.toFixed(digits)}${unit}`

  return (
    <div className="space-y-4">
      {/* 页头: 眉标 + 17px 级标题 + 发丝线下缘 (工作站语域) */}
      {/* Page head: eyebrow + capped title + hairline bottom edge */}
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-outline-variant/40 pb-3">
        <div>
          <div className="vs-eyebrow">
            {zh ? '乐器体检 · ACOUSTIC CHECK' : 'INSTRUMENT DOCTOR · ACOUSTIC CHECK'}
          </div>
          <h1 className="mt-1 text-lg font-semibold text-on-surface sm:text-xl">
            {zh ? 'Instrument Doctor · 乐器声学体检' : 'Instrument Doctor · Acoustic Check'}
          </h1>
          <p className="mt-1 max-w-3xl text-xs leading-relaxed text-on-surface-variant">
            {zh
              ? '上传一段录音: 后端计算声学指标与调音偏差, 波形在浏览器本地解码绘制。'
              : 'Upload a recording: the backend computes acoustic metrics and tuning offset; the waveform is decoded locally in your browser.'}
          </p>
        </div>
      </header>

      {/* 免责声明: 常驻, 不得移除(任务契约) */}
      <div
        data-testid="id-disclaimer"
        className="flex items-start gap-2 border-l-2 border-l-champagne bg-champagne-soft/40 p-3 text-xs text-secondary"
      >
        <Icon name="info" className="mt-0.5 text-[16px]" />
        <span>
          {zh
            ? 'Instrument Doctor 免责声明: 声学测量与异常提示, 非实体乐器故障诊断。琴弦/琴码/音柱等状态需实体检查; 调音估计基于自相关基频, 复调输入可能出八度错。'
            : 'Instrument Doctor disclaimer: acoustic measurement and anomaly hints — not a physical instrument diagnosis. Strings, bridge and soundpost need a physical check; the tuning estimate uses autocorrelation f0 and may mis-octave on polyphonic input.'}
        </span>
      </div>

      {/* 上传与参考频率 / upload + reference frequency */}
      <div className="vs-panel">
        <div className="vs-panel-head">
          <span>{zh ? '上传与参考频率 · Upload' : 'Upload & Reference'}</span>
          <span className="tabular-metrics text-[11px] text-silver-meta">WAV / FLAC / MP3</span>
        </div>
        <div className="px-4 py-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="btn-secondary cursor-pointer text-xs">
            <Icon name="upload_file" className="text-[16px]" />
            <span>{zh ? '选择音频 (WAV/FLAC/MP3)' : 'Choose audio (WAV/FLAC/MP3)'}</span>
            <input
              data-testid="id-file-input"
              type="file"
              accept=".wav,.flac,.mp3"
              className="hidden"
              onChange={(e) => {
                void pickFile(e.target.files?.[0] ?? null)
                e.currentTarget.value = ''
              }}
            />
          </label>
          <label className="flex items-center gap-1">
            <span className="text-on-surface-variant">{zh ? '参考频率(Hz)' : 'Reference (Hz)'}</span>
            <input
              data-testid="id-ref-hz"
              className="studio-input w-20"
              type="number"
              min={20}
              max={20000}
              step={1}
              value={refHz}
              onChange={(e) => setRefHz(e.target.value)}
            />
          </label>
          <button
            type="button"
            data-testid="id-analyze"
            className="btn-primary text-xs disabled:opacity-40"
            disabled={!file || loading}
            onClick={() => void runAnalyze(file)}
          >
            <Icon name="query_stats" className="text-[16px]" />
            {loading ? (zh ? '分析中…' : 'Analyzing…') : zh ? '重新分析' : 'Re-analyze'}
          </button>
          {file && (
            <span data-testid="id-file-name" className="text-on-surface-variant">
              {file.name} · {(file.size / 1024 / 1024).toFixed(2)} MB
            </span>
          )}
        </div>
        {refError && (
          <p data-testid="id-ref-error" className="mt-1 text-xs text-error">
            {refError}
          </p>
        )}
        {loading && (
          <p data-testid="id-loading" className="mt-2 flex items-center gap-2 text-xs text-primary">
            <span className="vs-status-dot" />
            {zh
              ? '上传并分析中: RMS / 噪声底 / SNR / 调音音分 / 衰减包络…'
              : 'Uploading and analyzing: RMS / noise floor / SNR / tuning cents / decay envelope…'}
          </p>
        )}
        {error && (
          <div
            data-testid="id-error"
            className="mt-2 rounded border border-error/40 bg-error/10 p-2 text-xs text-error"
          >
            {zh ? '分析失败' : 'Analysis failed'}
            {errorStatus !== null ? ` (HTTP ${errorStatus})` : ''}: {error}
          </div>
        )}
        {decodeError && (
          <p data-testid="id-waveform-error" className="mt-1 text-xs text-error">
            {decodeError}
          </p>
        )}
        </div>
      </div>

      {/* 空状态 / empty state */}
      {!file && !loading && (
        <div
          data-testid="id-empty"
          className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-outline-variant/40 p-8 text-center"
        >
          <Icon name="graphic_eq" className="text-[32px] text-silver-meta" />
          <p className="text-sm text-on-surface-variant">
            {zh
              ? '尚未选择音频。选择 WAV/FLAC/MP3 文件后自动开始分析; 指标需连接自托管后端。'
              : 'No audio selected. Picking a WAV/FLAC/MP3 file starts the analysis; metrics require the self-hosted backend.'}
          </p>
        </div>
      )}

      {/* 指标网格 / metrics grid */}
      {result && (
        <div className="vs-panel">
          <div className="vs-panel-head">
            <span>{zh ? '声学指标 · Acoustic Metrics' : 'Acoustic Metrics'}</span>
            <span className="tabular-metrics text-[11px] text-silver-meta">
              POST /api/v1/audiotools/analyze
            </span>
          </div>
          {/* 缝式十联读数 (不做十张描边小卡) */}
          {/* Seamed 10-cell readout strip (not ten outlined cards) */}
          <div data-testid="id-metrics" className="vs-strip grid grid-cols-2 gap-px rounded-none border-x-0 border-b-0 border-t-0 sm:grid-cols-3 lg:grid-cols-4">
            <MetricCard
              testid="id-metric-duration"
              label={zh ? '时长' : 'Duration'}
              value={num(result.duration_sec, 2, ' s')}
              hint={`${result.sample_rate} Hz · ${result.n_samples} samples`}
            />
            <MetricCard
              testid="id-metric-rms"
              label="RMS"
              value={num(result.rms)}
            />
            <MetricCard
              testid="id-metric-peak"
              label={zh ? '峰值' : 'Peak'}
              value={num(result.peak)}
            />
            <MetricCard
              testid="id-metric-noise-floor"
              label={zh ? '噪声底' : 'Noise floor'}
              value={num(result.noise_floor_rms)}
              hint={zh ? '最安静 10% 分窗' : 'quietest 10% windows'}
            />
            <MetricCard
              testid="id-metric-snr-ratio"
              label={zh ? '信噪比(线性)' : 'SNR (linear)'}
              value={result.snr_ratio === null ? '—' : `× ${num(result.snr_ratio, 2)}`}
              hint={result.snr_ratio === null ? (zh ? '静音/零噪声底, 不可测' : 'silent or zero noise floor') : undefined}
            />
            <MetricCard
              testid="id-metric-snr-db"
              label={zh ? '信噪比(dB)' : 'SNR (dB)'}
              value={num(result.snr_db, 1, ' dB')}
              hint={result.snr_db === null ? (zh ? '静音/零噪声底, 不可测' : 'silent or zero noise floor') : undefined}
            />
            <MetricCard
              testid="id-metric-zcr"
              label={zh ? '过零率' : 'Zero-crossing rate'}
              value={num(result.zero_crossing_rate, 4)}
              hint={`${num(result.zero_crossings_per_sec, 0)} /s`}
            />
            <MetricCard
              testid="id-metric-centroid"
              label={zh ? '谱质心' : 'Spectral centroid'}
              value={num(result.spectral_centroid_hz, 1, ' Hz')}
              hint={result.spectral_centroid_hz === null ? (zh ? '全静音' : 'silent input') : undefined}
            />
            <MetricCard
              testid="id-metric-tuning"
              label={zh ? '调音偏差' : 'Tuning deviation'}
              value={cents === null ? '—' : `${cents > 0 ? '+' : ''}${cents.toFixed(1)} cents`}
              hint={
                cents === null
                  ? zh
                    ? '未测出周期音高'
                    : 'no periodic pitch detected'
                  : `f0 ≈ ${num(result.tuning.estimated_f0_hz, 2, ' Hz')} · ref ${result.tuning.ref_hz} Hz`
              }
            />
            <MetricCard
              testid="id-metric-decay"
              label={zh ? '衰减时间常数' : 'Decay τ'}
              value={result.decay.tau_sec === null ? '—' : num(result.decay.tau_sec, 2, ' s')}
              hint={
                result.decay.tau_sec === null
                  ? zh
                    ? '无下降趋势(持续音)'
                    : 'no decay trend (sustained)'
                  : `${num(result.decay.envelope_db_per_sec, 1, ' dB/s')}`
              }
            />
          </div>
        </div>
      )}

      {/* 调音指针/色条 + 结论 / tuning meter + verdict */}
      {result && (
        <div className="vs-panel">
          <div className="vs-panel-head">
            <span>{zh ? '调音结论 · Tuning Verdict' : 'Tuning Verdict'}</span>
            <span className="tabular-metrics text-[11px] text-silver-meta">
              ±50¢ · ref {result.tuning.ref_hz} Hz
            </span>
          </div>
          <div className="px-4 py-4">
            <div data-testid="id-tuning-meter" className="relative h-14 select-none">
              {/* 色区硬切 (§2.4: 阈值无过渡色) — danger/warn/ok 五段实底拼接, 非渐变 */}
              {/* Hard-cut color zones — five solid segments, never a gradient */}
              <div className="absolute left-0 right-0 top-6 flex h-2 overflow-hidden rounded-full">
                <div className="h-full" style={{ width: '24%', background: 'var(--vs-danger)' }} />
                <div className="h-full" style={{ width: '18%', background: 'var(--vs-amber)' }} />
                <div className="h-full" style={{ width: '16%', background: 'var(--vs-teal)' }} />
                <div className="h-full" style={{ width: '18%', background: 'var(--vs-amber)' }} />
                <div className="h-full" style={{ width: '24%', background: 'var(--vs-danger)' }} />
              </div>
              {/* 中心 0 音分刻度 / center 0-cent tick */}
              <div className="absolute left-1/2 top-4 h-6 w-px bg-on-surface-variant" />
              {meterPos !== null && (
                <div
                  data-testid="id-tuning-pointer"
                  className={`absolute top-3 h-8 w-1.5 -translate-x-1/2 rounded-full border-2 ${
                    verdict && verdict.tone === 'ok' ? 'border-emerald-400' : 'border-on-surface'
                  } bg-graphite-deep`}
                  style={{ left: `${meterPos}%` }}
                />
              )}
              <div className="tabular-metrics absolute left-0 top-10 text-[10px] text-silver-meta">−50</div>
              <div className="tabular-metrics absolute left-1/2 top-10 -translate-x-1/2 text-[10px] text-silver-meta">0</div>
              <div className="tabular-metrics absolute right-0 top-10 text-[10px] text-silver-meta">+50</div>
            </div>
            {verdict && cents !== null ? (
              <p data-testid="id-tuning-verdict" className={`tabular-metrics mt-2 text-sm font-semibold ${VERDICT_TONE_CLASS[verdict.tone]}`}>
                {zh ? verdict.zh : verdict.en}
                <span className="ml-2 text-xs font-normal text-on-surface-variant">
                  {zh
                    ? `相对参考 ${result.tuning.ref_hz} Hz(±5 音分容差; 估计 f0 ≈ ${num(result.tuning.estimated_f0_hz, 2, ' Hz')})`
                    : `against ${result.tuning.ref_hz} Hz reference (±5-cent tolerance; estimated f0 ≈ ${num(result.tuning.estimated_f0_hz, 2, ' Hz')})`}
                </span>
              </p>
            ) : (
              <p data-testid="id-tuning-unvoiced" className="mt-2 text-sm text-on-surface-variant">
                {zh
                  ? '未测出稳定的周期音高(静音/噪声/复调) — 调音偏差不可用, 如实显示。'
                  : 'No stable periodic pitch detected (silence/noise/polyphony) — tuning offset unavailable, shown honestly.'}
              </p>
            )}
            {meterClamped && (
              <p className="mt-1 text-[10px] text-secondary">
                {zh
                  ? '偏差超出 ±50 音分量程, 指针已钳制在边缘; 数值以调音偏差为准。'
                  : 'Deviation exceeds the ±50-cent meter range; the pointer is clamped — read the numeric value.'}
              </p>
            )}
          </div>
        </div>
      )}

      {/* 波形(本地解码) + 衰减包络(后端数据) / waveform + decay canvases */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="vs-panel">
          <div className="vs-panel-head">
            <span>{zh ? '波形 · 本地解码' : 'Waveform · decoded locally'}</span>
            {buffer && (
              <span className="tabular-metrics text-[10px] text-silver-meta">
                {buffer.sampleRate} Hz · {buffer.numberOfChannels}ch
              </span>
            )}
          </div>
          <div className="p-4">
            <canvas
              ref={waveRef}
              data-testid="id-waveform"
              className="vs-well h-40 w-full"
            />
            {!buffer && (
              <p className="mt-2 text-[11px] text-on-surface-variant">
                {zh ? '上传文件后在此本地绘制波形。' : 'The waveform draws here locally after upload.'}
              </p>
            )}
          </div>
        </div>
        <div className="vs-panel">
          <div className="vs-panel-head">
            <span>{zh ? '衰减包络 · 后端数据' : 'Decay envelope · backend data'}</span>
            {result && (
              <span className="tabular-metrics text-[10px] text-silver-meta">
                τ = {result.decay.tau_sec === null ? '—' : `${result.decay.tau_sec.toFixed(2)} s`} ·{' '}
                {result.decay.n_windows} windows
              </span>
            )}
          </div>
          <div className="p-4">
            <canvas
              ref={decayRef}
              data-testid="id-decay"
              className="vs-well h-40 w-full"
            />
            {!result && (
              <p className="mt-2 text-[11px] text-on-surface-variant">
                {zh ? '分析完成后显示后端返回的衰减包络。' : 'Shows the backend decay envelope after analysis.'}
              </p>
            )}
          </div>
        </div>
      </div>

      {/* 音频工具面板(归一化/淡入淡出/裁剪/试听) */}
      <AudioToolsPanel />
    </div>
  )
}
