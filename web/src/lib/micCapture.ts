/**
 * 麦克风实时采集 + 单音音符事件状态机(V1.0 工作流 E)。
 * Live microphone capture + monophonic note-event state machine (V1.0 flow E).
 *
 * 范围 / Scope:
 *  - 本文件为新增文件: 不修改 audioEngine 既有行为(仅复用 detectPitchYIN /
 *    hzToMidi 纯函数), 后端零改动。
 *    New file only: reuses detectPitchYIN/hzToMidi from audioEngine without
 *    changing any existing behavior; backend untouched.
 *  - 采集链路: getUserMedia → AudioWorklet(内嵌代码字符串, 线性插值降采样至
 *    16 kHz) → 主线程 1024 样本窗/512 步进 → YIN → 状态机 → 音符事件。
 *    Capture chain: getUserMedia → AudioWorklet (embedded source string,
 *    linear-interp downsample to 16 kHz) → main-thread 1024-sample window
 *    with 512 hop → YIN → state machine → note events.
 *  - 诚实标注: 单音 YIN 检测 ≠ 多音转录(面板须注明"单音旋律输入")。
 *    Honest labeling: monophonic YIN is NOT polyphonic transcription.
 *
 * 可测性 / Testability:
 *  - MicNoteStateMachine 为纯逻辑(无浏览器 API, 时间戳由调用方注入),
 *    node --test / 直接 node 脚本可运行(见 web/tests/micCapture.stateMachine.test.mjs)。
 *    MicNoteStateMachine is pure logic (no browser APIs; timestamps are
 *    injected by the caller) and runs under plain node.
 *  - analyzePcmFrame 暴露单帧 PCM→(f0, confidence, rms, midi) 分析,
 *    供合成音频注入测试(OfflineAudioContext 无需浏览器)。
 *    analyzePcmFrame exposes per-frame PCM analysis for synthetic-audio
 *    injection tests without a browser.
 */
import { detectPitchYIN, hzToMidi } from './audioEngine.js'

// ---- 常量 / Constants -------------------------------------------------------
export const MIC_SAMPLE_RATE = 16000     // 工作let 降采样目标 (target rate)
export const MIC_CHUNK_SAMPLES = 512     // worklet 每包样本数 @16k (=32ms)
export const MIC_FRAME_SAMPLES = 1024    // YIN 分析窗 (analysis window, 64ms)
export const MIC_HOP_SAMPLES = 512       // 窗步进 (hop, 32ms — 起音时距精度)

// ---- 事件类型 / Event types -------------------------------------------------
export type MicNoteEventType = 'onset' | 'hold_end'

export interface MicNoteEvent {
  midi: number           // 取整 MIDI 0..127 (rounded integer pitch)
  confidence: number     // 事件帧 YIN 置信度 0..1 (frame confidence)
  timestampMs: number    // 调用方时钟基准的单调毫秒 (caller-clock monotonic ms)
  type: MicNoteEventType // 'onset'=新音符起音 / 'hold_end'=持续音结束
}

export interface MicFrameStats {
  rms: number
  f0: number | null
  confidence: number
  midi: number | null    // 连续值(未取整) (continuous, unrounded)
  timestampMs: number
  voiced: boolean        // 通过 RMS/置信度门限 (passed gates)
}

export interface MicNoteMachineOptions {
  rmsSilence?: number         // 静音 RMS 门限 (silence gate)
  rmsOnsetRatio?: number      // 起音: RMS 相对噪声底倍数 (onset: RMS vs noise floor)
  confidenceMin?: number      // 置信度门限(低于不输出) (confidence gate)
  pitchTolSemitones?: number  // 同音判定容差(覆盖揉弦) (same-note tolerance)
  retriggerSemitones?: number // 视为明显跳变的半音数 (notable-jump threshold)
  stableFrames?: number       // 起音所需连续稳定帧 (stable frames before onset)
  holdEndSilenceMs?: number   // 静音多久判定持续音结束 (silence → hold_end)
  midiMin?: number            // 有效音域下界(范围外按无声处理) (usable range)
  midiMax?: number
}

const MACHINE_DEFAULTS: Required<MicNoteMachineOptions> = {
  rmsSilence: 0.006,
  rmsOnsetRatio: 2.5,
  confidenceMin: 0.6,
  // 揉弦典型 ±0.5 半音, 容差取 0.7 避免把揉弦误判成跳变
  // (vibrato typically ±0.5 semitone — 0.7 avoids false retrigger)
  pitchTolSemitones: 0.7,
  retriggerSemitones: 1.5,
  stableFrames: 2,
  holdEndSilenceMs: 300,
  midiMin: 40,   // E2 — 覆盖小提琴/中音旋律区 (violin/viola melody range)
  midiMax: 88,   // E6
}

/** 起音/跳变候选的保鲜期(超龄重置, 防陈旧时间戳) / candidate freshness cap */
const CANDIDATE_MAX_AGE_MS = 800

function clampMidi(m: number, lo: number, hi: number): number {
  return Math.max(0, Math.min(127, Math.round(Math.max(lo, Math.min(hi, m)))))
}

interface FrameInput { rms: number; f0: number | null; confidence: number; timestampMs: number }

/**
 * 单音音符事件状态机(纯逻辑, node 可测)。
 * Monophonic note-event state machine (pure logic, node-testable).
 *
 * 状态 / States: IDLE(静音或无稳定音) → HELD(持续音)。
 * 规则 / Rules:
 *  - 静音检测: RMS 低于门限 → 无声帧(不输出)。
 *    Silence: RMS below gate → unvoiced frame (no output).
 *  - 起音检测: RMS 相对噪声底突增 + 连续 stableFrames 帧音高稳定 → onset。
 *    Onset: RMS jump above noise floor + `stableFrames` consecutive frames
 *    of stable pitch → onset.
 *  - 持续音去重: HELD 期间同音高(±容差)不重复发事件。
 *    Hold dedup: same pitch within tolerance during HELD emits nothing.
 *  - 重复音识别: 音高明显跳变(≥retriggerSemitones)稳定后先 hold_end 再
 *    onset(回到同音即为"重复音→新事件")。
 *    Repeat note: a stable notable pitch jump emits hold_end then onset —
 *    returning to the original pitch therefore yields a NEW event.
 *  - 持续音结束: 无声/无效帧持续 ≥holdEndSilenceMs → hold_end。
 *    Hold end: unvoiced for ≥holdEndSilenceMs → hold_end.
 *  - 置信度门限: 低于 confidenceMin 的帧按无声处理(不输出)。
 *    Confidence gate: low-confidence frames count as unvoiced.
 */
export class MicNoteStateMachine {
  private readonly opt: Required<MicNoteMachineOptions>
  private state: 'idle' | 'held' = 'idle'
  private heldMidi = 0              // HELD 中心音高(连续值, 缓慢跟踪) (drifting center)
  private lastVoicedTs = -Infinity  // 最近一帧有效音高时间 (last voiced frame)
  private lastConf = 0              // 最近有效帧置信度 (last voiced confidence)
  private noiseFloor: number | null = null
  private onsetCandidate: { midi: number; count: number; ts: number } | null = null
  private jumpCandidate: { midi: number; count: number; ts: number } | null = null

  constructor(options?: MicNoteMachineOptions) {
    this.opt = { ...MACHINE_DEFAULTS, ...options }
  }

  /** 会话边界重置(不跨会话残留) / reset at session boundary */
  reset(): void {
    this.state = 'idle'
    this.heldMidi = 0
    this.lastVoicedTs = -Infinity
    this.lastConf = 0
    this.noiseFloor = null
    this.onsetCandidate = null
    this.jumpCandidate = null
  }

  get holding(): boolean {
    return this.state === 'held'
  }

  /**
   * 喂入一帧分析结果 → 返回 0..2 个事件(onset + hold_end 可同帧)。
   * Feed one analyzed frame → 0..2 events (hold_end + onset can share a frame).
   */
  process(frame: FrameInput): MicNoteEvent[] {
    const events: MicNoteEvent[] = []
    const ts = frame.timestampMs
    const midiF = (frame.f0 !== null && Number.isFinite(frame.f0) && frame.f0 > 0)
      ? hzToMidi(frame.f0)
      : null
    const usable = midiF !== null
      && frame.confidence >= this.opt.confidenceMin
      && frame.rms >= this.opt.rmsSilence
      && midiF >= this.opt.midiMin && midiF <= this.opt.midiMax

    // 静音期更新噪声底(EMA, 只在无声帧更新) / track noise floor on silent frames
    if (frame.rms < this.opt.rmsSilence) {
      this.noiseFloor = this.noiseFloor === null
        ? frame.rms
        : this.noiseFloor * 0.9 + frame.rms * 0.1
    }

    if (!usable) {
      // 无声/低置信/超音域帧: 只推进持续音结束判定, 不输出任何 onset
      // (unvoiced frame: only advance hold-end logic, never an onset)
      if (this.state === 'held') {
        const silentFor = ts - this.lastVoicedTs
        if (silentFor >= this.opt.holdEndSilenceMs) {
          events.push({
            midi: clampMidi(this.heldMidi, this.opt.midiMin, this.opt.midiMax),
            confidence: this.lastConf,
            timestampMs: ts,
            type: 'hold_end',
          })
          this.state = 'idle'
          this.onsetCandidate = null
          this.jumpCandidate = null
        }
      } else if (this.onsetCandidate && ts - this.onsetCandidate.ts > CANDIDATE_MAX_AGE_MS) {
        this.onsetCandidate = null
      }
      return events
    }

    this.lastVoicedTs = ts
    this.lastConf = frame.confidence

    if (this.state === 'idle') {
      // 起音 RMS 门限: 至少是噪声底的 rmsOnsetRatio 倍(RMS 突增证据)
      // (onset RMS evidence: jump relative to tracked noise floor)
      const floor = this.noiseFloor ?? 0
      const rmsGate = Math.max(this.opt.rmsSilence, floor * this.opt.rmsOnsetRatio)
      if (frame.rms < rmsGate) {
        this.onsetCandidate = null          // 有声但太弱: 不起音(背景哼声)
        return events
      }
      if (!this.onsetCandidate || ts - this.onsetCandidate.ts > CANDIDATE_MAX_AGE_MS) {
        this.onsetCandidate = { midi: midiF, count: 1, ts }
        return events
      }
      if (Math.abs(midiF - this.onsetCandidate.midi) <= this.opt.pitchTolSemitones) {
        // 音高稳定: 慢速平均逼近真实中心 (slow average toward true center)
        this.onsetCandidate.midi =
          this.onsetCandidate.midi * 0.7 + midiF * 0.3
        this.onsetCandidate.count += 1
      } else {
        this.onsetCandidate = { midi: midiF, count: 1, ts }  // 滑音经过: 重算
      }
      if (this.onsetCandidate.count >= this.opt.stableFrames) {
        const midi = clampMidi(this.onsetCandidate.midi, this.opt.midiMin, this.opt.midiMax)
        events.push({ midi, confidence: frame.confidence,
                      timestampMs: this.onsetCandidate.ts, type: 'onset' })
        this.state = 'held'
        this.heldMidi = this.onsetCandidate.midi
        this.onsetCandidate = null
        this.jumpCandidate = null
      }
      return events
    }

    // ---- HELD ----
    if (Math.abs(midiF - this.heldMidi) <= this.opt.pitchTolSemitones) {
      // 同音持续: 去重不输出; 中心缓慢跟踪(音准漂移/揉弦) (dedup + drift track)
      this.jumpCandidate = null
      this.heldMidi = this.heldMidi * 0.9 + midiF * 0.1
      return events
    }
    // 离开同音带: 等待稳定跳变(明显跳变 + 稳定帧 → hold_end + onset)
    if (!this.jumpCandidate
        || Math.abs(midiF - this.jumpCandidate.midi) > this.opt.pitchTolSemitones
        || ts - this.jumpCandidate.ts > CANDIDATE_MAX_AGE_MS) {
      this.jumpCandidate = { midi: midiF, count: 1, ts }
      return events
    }
    this.jumpCandidate.midi = this.jumpCandidate.midi * 0.5 + midiF * 0.5
    this.jumpCandidate.count += 1
    if (this.jumpCandidate.count >= this.opt.stableFrames) {
      events.push({
        midi: clampMidi(this.heldMidi, this.opt.midiMin, this.opt.midiMax),
        confidence: this.lastConf,
        timestampMs: this.jumpCandidate.ts,
        type: 'hold_end',
      })
      const newMidi = clampMidi(this.jumpCandidate.midi, this.opt.midiMin, this.opt.midiMax)
      events.push({
        midi: newMidi,
        confidence: frame.confidence,
        timestampMs: this.jumpCandidate.ts,
        type: 'onset',
      })
      this.heldMidi = this.jumpCandidate.midi
      this.jumpCandidate = null
    }
    return events
  }
}

// ---- 单帧 PCM 分析 / Single-frame PCM analysis ------------------------------
export interface PcmFrameAnalysis { rms: number; f0: number | null
                                    confidence: number; midi: number | null }

/** 对一帧 16k PCM 做 YIN + RMS 分析(合成音频注入测试入口)。
 *  YIN + RMS analysis of one PCM frame (synthetic-audio injection entry). */
export function analyzePcmFrame(pcm: Float32Array, sampleRate: number): PcmFrameAnalysis {
  const r = detectPitchYIN(pcm, sampleRate, { minHz: 80, maxHz: 1600 })
  return {
    rms: r.rms,
    f0: r.f0,
    confidence: r.confidence,
    midi: r.f0 !== null ? hzToMidi(r.f0) : null,
  }
}

/** 便利封装: PCM 帧流 → 分析 → 状态机 → 事件(测试与实况共用路径)。
 *  Convenience: PCM frame → analyze → state machine (shared by tests & live). */
export function processPcmFrame(machine: MicNoteStateMachine, pcm: Float32Array,
                                sampleRate: number, timestampMs: number): MicNoteEvent[] {
  const a = analyzePcmFrame(pcm, sampleRate)
  return machine.process({ rms: a.rms, f0: a.f0, confidence: a.confidence,
                           timestampMs })
}

// ---- 帧装配器 / Frame assembler ---------------------------------------------
/**
 * 512 样本块 → 1024 分析窗(512 步进)装配器(纯逻辑, node 可测)。
 * Assembles 1024-sample analysis windows (512 hop) from 512-sample chunks
 * (pure logic, node-testable — MicCapture 的实况路径与测试共用)。
 * 语义 / Semantics: 窗口 = 最近 1024 个样本, 每分析一次丢弃最旧 512 个
 * (50% 重叠); peekFrame 只读拷贝, 消费统一在 dropHop。
 */
export class MicFrameAssembler {
  private pending: Float32Array[] = []
  private pendingLen = 0

  get buffered(): number { return this.pendingLen }

  reset(): void {
    this.pending = []
    this.pendingLen = 0
  }

  /** 喂入一块 16k PCM → 返回全部就绪的分析窗(0..n 个, 各 1024 样本)。 */
  push(chunk: Float32Array): Float32Array[] {
    if (chunk.length > 0) {
      this.pending.push(chunk)
      this.pendingLen += chunk.length
    }
    const frames: Float32Array[] = []
    while (this.pendingLen >= MIC_FRAME_SAMPLES) {
      frames.push(this.peekFrame())
      this.dropHop()
    }
    return frames
  }

  /** 只读拷贝最旧 1024 样本(不消费 — 消费在 dropHop 统一进行)。
   *  Read-only copy of the oldest 1024 samples (consumption in dropHop). */
  private peekFrame(): Float32Array {
    const out = new Float32Array(MIC_FRAME_SAMPLES)
    let filled = 0
    let idx = 0
    while (filled < MIC_FRAME_SAMPLES && idx < this.pending.length) {
      const head = this.pending[idx]
      const need = MIC_FRAME_SAMPLES - filled
      if (head.length <= need) {
        out.set(head, filled)
        filled += head.length
      } else {
        out.set(head.subarray(0, need), filled)
        filled = MIC_FRAME_SAMPLES
      }
      idx++
    }
    return out
  }

  /** 丢弃最旧 HOP 样本并同步计数(唯一消费点 — 保证 pendingLen 与队列一致)。 */
  private dropHop(): void {
    let toDrop = MIC_HOP_SAMPLES
    while (toDrop > 0 && this.pending.length > 0) {
      const head = this.pending[0]
      if (head.length <= toDrop) {
        toDrop -= head.length
        this.pending.shift()
      } else {
        this.pending[0] = head.subarray(toDrop)
        toDrop = 0
      }
    }
    this.pendingLen -= MIC_HOP_SAMPLES
  }
}

// ---- 实时采集 / Live capture -------------------------------------------------
export type MicCaptureStatus = 'idle' | 'requesting' | 'ready' | 'stopped' | 'error'
export type MicCaptureErrorKind = 'denied' | 'notfound' | 'unsupported' | 'worklet' | 'failed'

export class MicCaptureError extends Error {
  readonly kind: MicCaptureErrorKind
  constructor(kind: MicCaptureErrorKind, message: string) {
    super(message)
    this.name = 'MicCaptureError'
    this.kind = kind
  }
}

/**
 * AudioWorklet 处理器源码字符串(内嵌, 免构建步骤)。
 * Embedded AudioWorklet source (no separate build step).
 * 线性插值降采样 → 16 kHz, 每 512 样本打包 postMessage(可转移缓冲)。
 * Linear-interp resample to 16 kHz; posts 512-sample chunks (transferable).
 * 注意: 内部禁用模板字符串字面量, 避免与外层模板串冲突。
 * (No nested template literals inside, to coexist with the outer one.)
 */
const WORKLET_SOURCE = [
  'class VsMicDownsampleProcessor extends AudioWorkletProcessor {',
  '  constructor() {',
  '    super()',
  '    this.step = sampleRate / 16000',
  '    this.next = 1',
  '    this.t = 0',
  '    this.prev = 0',
  '    this.out = new Float32Array(512)',
  '    this.n = 0',
  '  }',
  '  process(inputs) {',
  '    const ch = inputs[0] && inputs[0][0]',
  '    if (!ch) return true',
  '    for (let i = 0; i < ch.length; i++) {',
  '      const cur = ch[i]',
  '      this.t++',
  '      while (this.next <= this.t) {',
  '        const alpha = this.next - (this.t - 1)',
  '        const v = alpha >= 1 ? cur : this.prev + (cur - this.prev) * alpha',
  '        this.out[this.n++] = v',
  '        if (this.n === this.out.length) {',
  '          const copy = this.out.slice()',
  '          this.port.postMessage(copy, [copy.buffer])',
  '          this.n = 0',
  '        }',
  '        this.next += this.step',
  '      }',
  '      this.prev = cur',
  '    }',
  '    return true',
  '  }',
  '}',
  "registerProcessor('vs-mic-downsample-16k', VsMicDownsampleProcessor)",
].join('\n')

export interface MicCaptureStartOptions {
  machine?: MicNoteStateMachine   // 外部注入状态机(可预配置/复用) (inject machine)
}

/**
 * 实时麦克风采集器 / Live microphone capture.
 * 职责: 权限请求(显式错误分类) → AudioWorklet 降采样 → YIN → 状态机 → 回调。
 * Responsibilities: permission request (explicit error taxonomy) → worklet
 * downsample → YIN → state machine → callbacks.
 */
export class MicCapture {
  private machine: MicNoteStateMachine | null = null
  private assembler = new MicFrameAssembler()
  private stream: MediaStream | null = null
  private ctx: AudioContext | null = null
  private node: AudioWorkletNode | null = null
  private src: MediaStreamAudioSourceNode | null = null
  private muteGain: GainNode | null = null
  private blobUrl: string | null = null
  private _status: MicCaptureStatus = 'idle'
  private _lastError: MicCaptureError | null = null

  onNoteEvent: ((e: MicNoteEvent) => void) | null = null
  onStats: ((s: MicFrameStats) => void) | null = null
  onStatus: ((s: MicCaptureStatus) => void) | null = null
  onError: ((e: MicCaptureError) => void) | null = null

  get status(): MicCaptureStatus { return this._status }
  get lastError(): MicCaptureError | null { return this._lastError }

  private setStatus(s: MicCaptureStatus): void {
    this._status = s
    this.onStatus?.(s)
  }

  private fail(e: MicCaptureError): MicCaptureError {
    this._lastError = e
    this.onError?.(e)
    this.setStatus('error')
    return e
  }

  /** 起始帧时间戳基准: performance.now()(面板 t 推导用同一时钟)。
   *  Timestamp basis: performance.now() (same clock as panel t derivation). */
  private nowMs(): number {
    return typeof performance !== 'undefined' ? performance.now() : Date.now()
  }

  /**
   * 请求权限并启动采集。已激活时幂等(先停再启)。
   * Request permission and start. Idempotent when already active (stop first).
   * 抛出 MicCaptureError(denied/notfound/unsupported/worklet/failed)。
   * Throws MicCaptureError with explicit kind.
   */
  async start(opts?: MicCaptureStartOptions): Promise<void> {
    if (this._status === 'ready') this.stop()
    this.machine = opts?.machine ?? new MicNoteStateMachine()
    this.assembler.reset()
    this._lastError = null

    const nav = navigator as unknown as {
      mediaDevices?: { getUserMedia: (c: unknown) => Promise<MediaStream> }
    }
    if (!nav.mediaDevices || typeof nav.mediaDevices.getUserMedia !== 'function') {
      throw this.fail(new MicCaptureError('unsupported',
        '浏览器不支持 getUserMedia / getUserMedia not supported'))
    }
    this.setStatus('requesting')
    // 采集链禁用浏览器降噪/回声消除(会破坏音高估计) — 与 Ensemble.tsx
    // 真实麦克风模式一致 (disable DSP that corrupts pitch estimation)
    let stream: MediaStream
    try {
      stream = await nav.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false,
                 autoGainControl: false, channelCount: 1 },
      })
    } catch (e) {
      const name = e instanceof Error ? e.name : ''
      if (name === 'NotAllowedError' || name === 'SecurityError') {
        throw this.fail(new MicCaptureError('denied',
          '麦克风权限被拒绝 — 请在浏览器地址栏授权后重试 / permission denied'))
      }
      if (name === 'NotFoundError' || name === 'DevicesNotFoundError'
          || name === 'OverconstrainedError') {
        throw this.fail(new MicCaptureError('notfound',
          '未找到可用麦克风设备 / no microphone device found'))
      }
      throw this.fail(new MicCaptureError('failed',
        `麦克风启动失败: ${String(e)}`))
    }
    this.stream = stream

    const AC = (window as unknown as {
      AudioContext: typeof AudioContext
      webkitAudioContext?: typeof AudioContext
    }).AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
    if (!AC) {
      this.stop()
      throw this.fail(new MicCaptureError('unsupported', '浏览器不支持 Web Audio'))
    }
    let ctx: AudioContext
    let node: AudioWorkletNode
    try {
      ctx = new AC()
      this.ctx = ctx
      this.blobUrl = URL.createObjectURL(new Blob([WORKLET_SOURCE],
        { type: 'application/javascript' }))
      await ctx.audioWorklet.addModule(this.blobUrl)
      URL.revokeObjectURL(this.blobUrl)
      this.blobUrl = null
      node = new AudioWorkletNode(ctx, 'vs-mic-downsample-16k',
        { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] })
    } catch (e) {
      this.stop()
      throw this.fail(new MicCaptureError('worklet',
        `AudioWorklet 初始化失败: ${String(e)}`))
    }
    this.node = node
    node.port.onmessage = (ev: MessageEvent<Float32Array>) => this.handleChunk(ev.data)
    this.src = ctx.createMediaStreamSource(stream)
    // 静音增益兜底连接: 保证 worklet 处于渲染图(0 输出场景差异) —
    // 增益 0, 不出声 (mute gain keeps the worklet in the render graph)
    this.muteGain = ctx.createGain()
    this.muteGain.gain.value = 0
    this.src.connect(node)
    node.connect(this.muteGain)
    this.muteGain.connect(ctx.destination)
    if (ctx.state === 'suspended') await ctx.resume()
    this.machine.reset()
    this.setStatus('ready')
  }

  /** 停止采集并释放资源(幂等) / stop and release (idempotent) */
  stop(): void {
    this.node?.port.close?.()
    try { this.node?.disconnect() } catch { /* already disconnected */ }
    try { this.src?.disconnect() } catch { /* already disconnected */ }
    try { this.muteGain?.disconnect() } catch { /* already disconnected */ }
    this.node = null
    this.src = null
    this.muteGain = null
    this.stream?.getTracks().forEach((tr) => tr.stop())
    this.stream = null
    if (this.ctx) void this.ctx.close().catch(() => undefined)
    this.ctx = null
    if (this.blobUrl) { URL.revokeObjectURL(this.blobUrl); this.blobUrl = null }
    this.assembler.reset()
    if (this._status === 'ready' || this._status === 'requesting') this.setStatus('stopped')
  }

  /** worklet 512 样本块 → MicFrameAssembler(1024 窗/512 步进) → YIN →
   *  状态机 → 回调。帧装配逻辑在纯类中(node 单测覆盖)。
   *  Chunk → assembler (1024 frame / 512 hop) → YIN → machine → callbacks. */
  private handleChunk(chunk: Float32Array): void {
    if (!this.machine || this._status !== 'ready') return
    for (const frame of this.assembler.push(chunk)) {
      const ts = this.nowMs()
      const a = analyzePcmFrame(frame, MIC_SAMPLE_RATE)
      const midi = a.midi
      // 显示用 voiced 标记(镜像 MicNoteStateMachine 默认门限; 权威判定在
      // 状态机内) (display-only flag mirroring machine defaults; the state
      // machine applies the authoritative gates itself)
      const voiced = midi !== null && a.confidence >= 0.6 && a.rms >= 0.006
      this.onStats?.({ rms: a.rms, f0: a.f0, confidence: a.confidence,
                       midi, timestampMs: ts, voiced })
      for (const ev of this.machine.process({ rms: a.rms, f0: a.f0,
                                              confidence: a.confidence, timestampMs: ts })) {
        this.onNoteEvent?.(ev)
      }
    }
  }
}
