/**
 * AudioTools / Instrument Doctor 领域层(V1.0 工作流 J)。
 *
 * 职责 / Responsibilities:
 *  - 后端契约客户端: POST /api/v1/audiotools/analyze 与 /normalize
 *    (契约镜像 docs/API_CONTRACT.md §6; 真实 fetch, 禁 Mock)
 *  - 本地 PCM 处理: 手写线性淡入淡出(不依赖 OfflineAudioContext 节点图,
 *    确定性逐样本增益, 便于核对) — 裁剪复用 lib/audioExport.ts 的
 *    trimAudioBuffer, WAV 编码复用 encodeWavBlob。
 *
 * 诚实边界 / Honest limits:
 *  - analyze 的全部指标(RMS/SNR/噪声底/调音音分/衰减包络)来自后端真实
 *    DSP(engines/audiotools/analysis.py); 前端不计算也不伪造任何指标。
 *  - 波形解码/淡入淡出/裁剪/试听全部在浏览器本地完成, 音频不出本机;
 *    归一化则必须上传后端(前端仅透传返回的 WAV 与 X-Violinsense-* 头)。
 */

// ---- 后端契约类型(镜像 /audiotools/analyze 响应, 见 API_CONTRACT.md §6) ----
// Backend contract types mirroring the /audiotools/analyze response payload.
export interface AudiotoolsTuning {
  ref_hz: number
  estimated_f0_hz: number | null
  deviation_cents: number | null
  method: string
}

export interface AudiotoolsDecay {
  window_sec: number
  n_windows: number
  times_sec: number[]
  rms: number[]
  tau_sec: number | null
  envelope_slope_per_sec: number | null
  envelope_db_per_sec: number | null
}

export interface AudiotoolsAnalyzeResult {
  sample_rate: number
  n_samples: number
  duration_sec: number
  rms: number
  peak: number
  noise_floor_rms: number
  snr_ratio: number | null
  snr_db: number | null
  zero_crossing_rate: number
  zero_crossings_per_sec: number
  spectral_centroid_hz: number | null
  tuning: AudiotoolsTuning
  decay: AudiotoolsDecay
  disclaimer: string
}

/** /normalize 的结果: WAV Blob + 增益/前后峰值(来自 X-Violinsense-* 响应头)。 */
export interface AudiotoolsNormalizeResult {
  blob: Blob
  gain: number | null
  peakIn: number | null
  peakOut: number | null
}

/** 带状态码的 API 错误: status=0 表示网络层失败(后端不可达等)。 */
export class AudiotoolsApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'AudiotoolsApiError'
    this.status = status
  }
}

/** 从 FastAPI 错误体提取 detail(字符串或校验错误数组), 失败回退状态码文本。 */
async function extractErrorMessage(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown }
    const detail = body.detail
    if (typeof detail === 'string' && detail) return detail
    if (detail != null) {
      const text = JSON.stringify(detail)
      return text.length > 300 ? `${text.slice(0, 300)}…` : text
    }
  } catch {
    // 响应体不是 JSON(网关错误页等) — 回退 HTTP 状态行
    // Body was not JSON (proxy error page etc.) — fall back to the status line.
  }
  return `HTTP ${res.status}`
}

/** 响应头解析为有限数值; 缺失/非法 → null(不伪造 0)。 */
function headerNumber(res: Response, name: string): number | null {
  const raw = res.headers.get(name)
  if (raw === null) return null
  const value = Number.parseFloat(raw)
  return Number.isFinite(value) ? value : null
}

/**
 * POST /api/v1/audiotools/analyze: 上传音频 → 信号统计 + 调音偏差 + 衰减包络。
 * refHz 由调用方负责校验(20–20000), 后端会再做一次同范围校验(422)。
 */
export async function analyzeAudio(
  file: File,
  refHz: number,
  apiBase: string,
): Promise<AudiotoolsAnalyzeResult> {
  const form = new FormData()
  form.append('file', file, file.name || 'upload.wav')
  form.append('ref_hz', String(refHz))
  let res: Response
  try {
    res = await fetch(`${apiBase}/api/v1/audiotools/analyze`, { method: 'POST', body: form })
  } catch (err) {
    // 网络层失败(未配置地址/断网/CORS): status=0, 消息保留原始原因
    // Network-level failure (no base URL, offline, CORS): status=0 keeps the cause.
    throw new AudiotoolsApiError(0, `network error: ${(err as Error).message}`)
  }
  if (!res.ok) throw new AudiotoolsApiError(res.status, await extractErrorMessage(res))
  const data = (await res.json()) as AudiotoolsAnalyzeResult
  // 轻量形状核验: 关键字段缺失说明对端不是本契约的后端
  // Light shape check: missing key fields means the peer is not this contract's backend.
  if (
    data == null ||
    typeof data.duration_sec !== 'number' ||
    typeof data.rms !== 'number' ||
    data.tuning == null ||
    data.decay == null ||
    !Array.isArray(data.decay.times_sec) ||
    !Array.isArray(data.decay.rms)
  ) {
    throw new AudiotoolsApiError(res.status, 'unexpected response shape from /audiotools/analyze')
  }
  return data
}

/**
 * POST /api/v1/audiotools/normalize: 峰值归一化 → WAV Blob(PCM_16)。
 * 增益与前后峰值取自 X-Violinsense-Gain / -Peak-In / -Peak-Out 响应头。
 */
export async function normalizeAudio(
  file: File,
  targetPeak: number,
  apiBase: string,
): Promise<AudiotoolsNormalizeResult> {
  const form = new FormData()
  form.append('file', file, file.name || 'upload.wav')
  form.append('target_peak', String(targetPeak))
  let res: Response
  try {
    res = await fetch(`${apiBase}/api/v1/audiotools/normalize`, { method: 'POST', body: form })
  } catch (err) {
    throw new AudiotoolsApiError(0, `network error: ${(err as Error).message}`)
  }
  if (!res.ok) throw new AudiotoolsApiError(res.status, await extractErrorMessage(res))
  const blob = await res.blob()
  return {
    blob,
    gain: headerNumber(res, 'X-Violinsense-Gain'),
    peakIn: headerNumber(res, 'X-Violinsense-Peak-In'),
    peakOut: headerNumber(res, 'X-Violinsense-Peak-Out'),
  }
}

// ---- 本地处理(纯浏览器, 音频不出本机) / Local processing (in-browser only) ----

export interface FadeParams {
  /** 淡入时长(秒, ≥0): 0 表示不做淡入。Fade-in length in seconds (≥0). */
  fadeInSec: number
  /** 淡出时长(秒, ≥0): 0 表示不做淡出。Fade-out length in seconds (≥0). */
  fadeOutSec: number
}

function newAudioBufferLike(buffer: AudioBuffer, length: number): AudioBuffer {
  // 与 audioExport.ts 同一模式: 临时 AudioContext 仅为 createBuffer, 即用即关
  // Same pattern as audioExport.ts: a temp AudioContext only for createBuffer.
  const AC =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
  const ctx = new AC()
  try {
    return ctx.createBuffer(buffer.numberOfChannels, Math.max(1, length), buffer.sampleRate)
  } finally {
    void ctx.close()
  }
}

/**
 * 手写线性淡入淡出(逐样本增益包络): 前 fadeInSec 样本增益从 0 线性升到 1,
 * 后 fadeOutSec 样本从 1 线性降到 0; 两段重叠(极短音频)时增益相乘, 包络
 * 连续且不会超过 1。输入 buffer 不被修改, 返回新 buffer。
 *
 * Hand-written linear fades (per-sample gain envelope): gain ramps 0→1 over
 * the first fadeInSec and 1→0 over the last fadeOutSec; when the two regions
 * overlap (very short audio) the gains multiply, keeping the envelope
 * continuous and ≤ 1. The input buffer is left untouched; a new one returns.
 */
export function applyFades(buffer: AudioBuffer, params: FadeParams): AudioBuffer {
  const sr = buffer.sampleRate
  const n = buffer.length
  const nIn = Math.max(0, Math.min(n, Math.round(params.fadeInSec * sr)))
  const nOut = Math.max(0, Math.min(n, Math.round(params.fadeOutSec * sr)))
  if (nIn === 0 && nOut === 0) return buffer
  const out = newAudioBufferLike(buffer, n)
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const src = buffer.getChannelData(c)
    const dst = out.getChannelData(c)
    for (let i = 0; i < n; i++) {
      let g = 1
      if (nIn > 0 && i < nIn) g *= i / nIn
      if (nOut > 0 && i >= n - nOut) g *= (n - 1 - i) / nOut
      dst[i] = src[i] * g
    }
  }
  return out
}

/**
 * 峰值归一化(WAV Blob)下载文件名: 保留原扩展名前的词干, 后缀 -normalized。
 * Download filename for the normalized WAV: original stem + "-normalized".
 */
export function normalizedFileName(original: string | null | undefined): string {
  const base = (original || 'audio').replace(/[\\/]/g, '_')
  const stem = base.includes('.') ? base.replace(/\.[^.]+$/, '') : base
  return `${stem || 'audio'}-normalized.wav`
}
