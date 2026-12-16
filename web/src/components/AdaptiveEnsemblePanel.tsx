/**
 * Adaptive Ensemble 产品模式 V2(V0.5-E Round 2)。
 *
 * 修复(评审 P0.2/P0.3/P0.4):
 *  - 演奏时钟: 不可变 onset 时间(observation_time = onset_beats×60/BPM,
 *    谱面休止/长音天然正确), 每事件捕获自己的常量 — 不再共用可变 now
 *  - tick 由 performance.now() 实际经过时间推导(禁止人工累加共享变量)
 *  - 精确音频排程: 服务端 when_sec(会话单调时)→ AudioContext 时间
 *    (首帧建立 origin 映射), 采样预取 + noteOn(when)
 *  - event_id 去重; 重复消息不重复发声
 *  - 停止/重置: engine.newGeneration() 作废在途异步 + 关闭旧 WS
 *
 * A1/A2 收尾(V0.5-E):
 *  - A1.1: diag.committed 只收有限值(Number.isFinite 排除 null/undefined/
 *    NaN/±∞), state 与 tick 帧分开计数 — tick 帧无 committed_index
 *  - A1.3: 采样预取失败不再静默(全部失败→引擎错误不建会话; 部分失败→警示)
 *  - A2: Web MIDI 输入(lib/webMidi.ts)→ 复用 observe 发送路径; 单音契约
 *    (同 pitch Off→On 才算重复触发); 设备断开/重连状态显示; 无设备显示
 *    "MIDI 不可用", 确定性回放完全不受影响
 *
 * V1.0 工作流 E(麦克风输入):
 *  - 输入模式选择(replay/mic, data-testid=ae-input-mode): mic 模式下
 *    演奏声部由麦克风驱动(lib/micCapture.ts: AudioWorklet 16k 采集 → YIN
 *    → 音符事件状态机), onset → observe(取整 midi), hold_end → observe
 *    (midi=null, 与 MIDI Note Off 同契约); replay 模式行为完全不变
 *  - HOLD 显示: >3s 无有效输入 → "等待演奏者"(持续音去重期间不算无输入)
 *  - 显式错误: 权限拒绝/无设备/断连均文字呈现, 不静默
 *  - 诚实标注: 单音 YIN 检测 ≠ 多音转录(界面注明"单音旋律输入")
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { midiToNoteName } from '../lib/audioEngine'
import { InstrumentAudioEngine } from '../lib/instrumentAudio'
import { MicCapture } from '../lib/micCapture'
import type { MicCaptureStatus, MicFrameStats, MicNoteEvent } from '../lib/micCapture'
import { WebMidiInput } from '../lib/webMidi'
import type { MidiInputInfo, MidiLinkStatus, MidiNoteEvent } from '../lib/webMidi'

interface PartEvent { midi: number; onset_beats: number; dur_beats?: number; velocity?: number }
interface Part { part_id: string; program: number; chan: number; events: PartEvent[] }
interface StateFrame {
  type: string
  committed_index: number
  committed_beats: number
  committed_epoch: number
  committed_tempo_ratio: number
  confidence: number
  uncertainty: number
  state: string
  scheduler_state: string
  relocalization_pending: boolean
  sequence_id: number
  events: Array<{ event_id: number; kind: string; channel: number; key: number
                 velocity: number; when_sec: number; epoch: number; note_id: number
                 program: number }>
}

// 原创 demo(与 backend/tests/fixtures/ensemble_demo_piece.json 同源, 19 音符)
const DEMO_PARTS: Part[] = [
  { part_id: 'violin', program: 40, chan: 0, events: [
    { midi: 72, onset_beats: 0 }, { midi: 74, onset_beats: 1 },
    { midi: 76, onset_beats: 2 }, { midi: 77, onset_beats: 3 },
    { midi: 79, onset_beats: 4, dur_beats: 2 }, { midi: 76, onset_beats: 6 },
    { midi: 77, onset_beats: 7 }, { midi: 79, onset_beats: 8, dur_beats: 2 },
    { midi: 81, onset_beats: 10 }, { midi: 79, onset_beats: 11, dur_beats: 3 },
  ] },
  { part_id: 'piano', program: 0, chan: 1, events: [
    { midi: 48, onset_beats: 0, dur_beats: 2, velocity: 70 },
    { midi: 55, onset_beats: 0, dur_beats: 2, velocity: 60 },
    { midi: 53, onset_beats: 4, dur_beats: 2, velocity: 70 },
    { midi: 60, onset_beats: 4, dur_beats: 2, velocity: 60 },
    { midi: 55, onset_beats: 8, dur_beats: 3, velocity: 70 },
    { midi: 62, onset_beats: 8, dur_beats: 3, velocity: 60 },
  ] },
  { part_id: 'guitar', program: 24, chan: 2, events: [
    { midi: 43, onset_beats: 0, dur_beats: 4, velocity: 65 },
    { midi: 50, onset_beats: 4, dur_beats: 4, velocity: 65 },
    { midi: 43, onset_beats: 8, dur_beats: 4, velocity: 65 },
  ] },
]

const BPM = 96
const SPB = 60 / BPM

export function AdaptiveEnsemblePanel() {
  const [wsState, setWsState] = useState<'idle' | 'connecting' | 'ready' | 'error'>('idle')
  const [engineState, setEngineState] = useState<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const [frame, setFrame] = useState<StateFrame | null>(null)
  const [running, setRunning] = useState(false)
  const [voice, setVoice] = useState<'violin' | 'piano' | 'guitar'>('violin')
  const engineRef = useRef<InstrumentAudioEngine | null>(null)
  const wsRef = useRef<WebSocket | null>(null)
  const timersRef = useRef<number[]>([])
  const seenEvents = useRef<Set<number>>(new Set())
  const running2 = useRef(false)
  useEffect(() => { running2.current = running }, [running])
  const diagRef = useRef<{ noteOnKeys: string[]; noteOffKeys: string[]
                           committed: number[]
                           committedByFrame: { state: number[]; tick: number[] }
                           framesState: number; framesTick: number
                           finished: boolean
                           activeVoices: number } | null>(null)
  const originRef = useRef<{ session: number; ctx: number } | null>(null)
  // ---- A1.3: 预取失败警示(全部失败走 engineState=error, 部分失败仅警示) ----
  const [prefetchWarn, setPrefetchWarn] = useState<string | null>(null)
  // ---- A2: Web MIDI 输入 ----
  const midiRef = useRef<WebMidiInput | null>(null)
  const [midiStatus, setMidiStatus] = useState<MidiLinkStatus>('idle')
  const [midiInputs, setMidiInputs] = useState<MidiInputInfo[]>([])
  const [midiSelected, setMidiSelected] = useState('')
  // observe 单调发送路径(会话内装配, 见 start()): 后端对 observe 有严格
  // 单调校验(t < last_t - 1e-9 → error 帧), 前端钳制镜像 last_t
  const sendObserveRef = useRef<((t: number, midi: number | null) => void) | null>(null)
  const sessionStartRef = useRef(0)      // performance.now() 会话时钟基准
  const lastObserveTRef = useRef(0)      // 已发送 observe 的最大 t(单调钳制)
  // ---- E(V1.0): 麦克风输入(单音旋律) ----
  const [inputMode, setInputMode] = useState<'replay' | 'mic'>('replay')
  const micRef = useRef<MicCapture | null>(null)
  const [micStatus, setMicStatus] = useState<MicCaptureStatus>('idle')
  const [micError, setMicError] = useState<string | null>(null)
  const [micWaiting, setMicWaiting] = useState(false)   // >3s 无有效输入
  const [micLive, setMicLive] = useState<{ midi: number | null; rms: number } | null>(null)
  const micLiveRef = useRef<{ midi: number | null; rms: number } | null>(null)
  const lastInputAtRef = useRef(0)       // 最近有效输入(帧或事件)时间
  // E: 麦克风链路诊断计数(与 __aeDiag 同模式的 e2e 断言入口)
  const micDiagRef = useRef({ frames: 0, voiced: 0, events: 0 })

  const clearTimers = useCallback(() => {
    timersRef.current.forEach((id) => window.clearTimeout(id))
    timersRef.current = []
  }, [])

  const stopAll = useCallback(() => {
    clearTimers()
    engineRef.current?.newGeneration()
    engineRef.current?.allNotesOff()
    try { wsRef.current?.close() } catch { /* already closed */ }
    wsRef.current = null
    sendObserveRef.current = null          // MIDI observe 通路随会话关闭
    midiRef.current?.resetHeld()           // 单音状态机不跨会话残留
    micRef.current?.stop()                 // E: 麦克风采集随会话停止
    setMicWaiting(false)
    setMicLive(null)
    setRunning(false)
  }, [])

  useEffect(() => () => {
    clearTimers()
    engineRef.current?.dispose()
    midiRef.current?.dispose()             // 释放 MIDI 绑定与回调
    micRef.current?.stop()                 // E: 释放麦克风/音频上下文
    try { wsRef.current?.close() } catch { /* closed */ }
  }, [])

  // A2: 挂载时被动探测 Web MIDI 支持(仅特性检测, 不弹权限对话框) —
  // 不支持的浏览器立即显示"MIDI 不可用", 确定性回放入口不受影响
  useEffect(() => {
    if (!('requestMIDIAccess' in navigator)) setMidiStatus('unsupported')
  }, [])

  // A2: MIDI Note On/Off → 复用现有 observe 发送路径。
  // Note Off 不携带音高证据(midi=null, WS 契约允许) — 避免被 Align
  // 当作同 pitch 二次 onset; Note On 才是真实的演奏观测
  const handleMidiNote = useCallback((n: MidiNoteEvent) => {
    const send = sendObserveRef.current
    if (!send) return                      // 会话未运行: 不产生 observe
    const t = 0.1 + (performance.now() - sessionStartRef.current) / 1000
    send(t, n.on ? n.midi : null)
  }, [])

  // A2: 用户手势内请求 MIDI 权限; 设备列表/状态经回调镜像到 React state
  const enableMidi = useCallback(async () => {
    const midi = midiRef.current ?? new WebMidiInput()
    midiRef.current = midi
    midi.onStatus = setMidiStatus
    midi.onInputs = (list: MidiInputInfo[]) => {
      setMidiInputs(list)
      setMidiSelected(midi.selection)      // 与 lib 自动选择/重连自愈保持一致
    }
    midi.onNote = handleMidiNote
    await midi.request()
  }, [handleMidiNote])

  // E(V1.0): 麦克风音符事件 → 复用 observe 单调发送路径。onset 携带取整
  // 音高证据(后端契约要求整数 midi), hold_end 不携带(midi=null — 与
  // MIDI Note Off 同契约: 标记"时间推进但无音高证据", 谱面休止对齐正确)
  const handleMicNote = useCallback((ev: MicNoteEvent) => {
    micDiagRef.current.events += 1
    lastInputAtRef.current = performance.now()
    setMicWaiting(false)
    const send = sendObserveRef.current
    if (!send) return                      // 会话未运行: 不产生 observe
    const midi = ev.type === 'onset'
      ? Math.max(0, Math.min(127, Math.round(ev.midi))) : null
    const t = 0.1 + (performance.now() - sessionStartRef.current) / 1000
    send(t, midi)
  }, [])

  // E(V1.0): 实时电平/音高写入 ref(等待定时器节流刷入 state, 避免 32ms
  // 一帧 setState 重渲)。持续音去重期间也算"有输入" — 否则长音会误显示
  // "等待演奏者"
  const handleMicStats = useCallback((s: MicFrameStats) => {
    micDiagRef.current.frames += 1
    if (s.voiced) micDiagRef.current.voiced += 1
    if (s.voiced) lastInputAtRef.current = performance.now()
    micLiveRef.current = { midi: s.midi, rms: s.rms }
  }, [])

  // E(V1.0): HOLD 显示 — mic 模式下 >3s 无有效输入 → "等待演奏者";
  // 同一定时器把 micLiveRef 节流刷进 state(实时音高/电平显示)
  useEffect(() => {
    if (!running || inputMode !== 'mic' || wsState !== 'ready') {
      setMicWaiting(false)
      return
    }
    const id = window.setInterval(() => {
      setMicLive(micLiveRef.current)
      setMicWaiting(performance.now() - lastInputAtRef.current > 3000)
    }, 250)
    timersRef.current.push(id as unknown as number)
    return () => { window.clearInterval(id) }
  }, [running, inputMode, wsState])

  const handleFrame = useCallback((f: StateFrame) => {
    setFrame(f)
    const engine = engineRef.current
    if (!engine) return
    engine.currentEpoch = f.committed_epoch
    const diag = diagRef.current
    if (diag) {
      // A1.1: 只收有限值 — Number.isFinite 同时排除 null/undefined/NaN/±∞
      // (null 进入序列会让 Math.max 传染 NaN, 破坏单调性断言);
      // state 与 tick 帧分开计数, tick 帧无 committed_index 不混入 state 序列
      if (f.type === 'state') diag.framesState += 1
      else diag.framesTick += 1
      if (Number.isFinite(f.committed_index)) {
        diag.committed.push(f.committed_index)
        diag.committedByFrame[f.type === 'state' ? 'state' : 'tick']
          .push(f.committed_index)
      }
      diag.finished = f.scheduler_state === 'STOP'
      diag.activeVoices = engine.activeVoiceCount
    }
    if (!originRef.current && f.events.length > 0) {
      originRef.current = { session: f.events[0].when_sec, ctx: engine.audioContextTime }
    }
    const origin = originRef.current
    for (const e of f.events) {
      if (seenEvents.current.has(e.event_id)) continue   // event_id 去重(P0.3)
      seenEvents.current.add(e.event_id)
      if (diag) {
        if (e.kind === 'noteon') diag.noteOnKeys.push(`${e.epoch}:${e.note_id}`)
        if (e.kind === 'noteoff') diag.noteOffKeys.push(`${e.epoch}:${e.note_id}`)
      }
      if (e.kind === 'noteon') {
        // P0.4: when_sec(会话单调时)→ AudioContext 时间(首帧原点映射)
        const whenCtx = origin
          ? origin.ctx + Math.max(0, e.when_sec - origin.session) : undefined
        void engine.noteOn(e.epoch, e.note_id, e.channel, e.program,
                           e.key, e.velocity, whenCtx).catch(() => undefined)
      } else if (e.kind === 'noteoff') {
        engine.noteOff(e.epoch, e.note_id)               // (epoch, note_id) 精确对应
      } else if (e.kind === 'alloff') {
        engine.allNotesOff()
      } else if (e.kind === 'pedal_off') {
        // MVP 无踏板模拟 — pedal_off 独立处理, 不等价于取消整个 epoch
        void e
      }
    }
  }, [])

  const start = useCallback(async () => {
    stopAll()                        // 重复开始前关闭旧 WS/旧代(评审 P0:
    // 组件内必须用自有 stopAll, 裸 stop() 会解析到 window.stop() 致
    // 音频/会话清理完全未执行)
    seenEvents.current = new Set()
    originRef.current = null
    lastObserveTRef.current = 0
    setPrefetchWarn(null)
    setMicError(null)                      // E: 新会话清空上次麦克风错误
    setMicWaiting(false)
    setEngineState('loading')
    const engine = engineRef.current ?? new InstrumentAudioEngine()
    engineRef.current = engine
    try {
      await engine.initialize()      // 用户手势内解锁 AudioContext
    } catch (e) {
      setEngineState('error')
      engine.lastError = String(e)
      return
    }
    if (engine.audioContextState !== 'running') {
      setEngineState('error')
      engine.lastError = `AudioContext state=${engine.audioContextState}`
      return
    }
    ;(window as unknown as { __aeEngine?: unknown }).__aeEngine = engine
    diagRef.current = { noteOnKeys: [], noteOffKeys: [], committed: [],
                        committedByFrame: { state: [], tick: [] },
                        framesState: 0, framesTick: 0,
                        finished: false, activeVoices: 0 }
    ;(window as unknown as { __aeDiag?: unknown }).__aeDiag = diagRef.current
    // 采样预热(P0.4): 全 parts 全音符批量预取, 首跑不卡按需渲染
    // A1.3: 失败不再静默 — 全部失败→引擎错误且不建会话(不静默降级);
    // 部分失败→警示条, 缺失音高播放时仍会按需重试
    const warm: Array<{ program: number; key: number }> = []
    for (const p of DEMO_PARTS)
      for (const ev of p.events)
        warm.push({ program: p.program, key: Math.max(48, Math.min(84, ev.midi)) })
    const pf = await engine.prefetch(warm)
    if (pf.total > 0 && pf.rejected === pf.total) {
      engine.lastError =
        `采样预热全部失败(${pf.rejected}/${pf.total})— 检查 /api/v1/ensemble/instruments`
      setEngineState('error')
      return
    }
    if (pf.rejected > 0)
      setPrefetchWarn(`采样预热部分失败(${pf.rejected}/${pf.total})— 缺失音高播放时按需重试`)
    setEngineState('ready')
    // E(V1.0): mic 模式 — 会话创建前先请求麦克风权限(拒绝/无设备显式报错
    // 且不建孤儿会话); 事件回调先挂, sendObserveRef 在 WS 建立后才有值,
    // 握手期间的事件自然丢弃
    if (inputMode === 'mic') {
      const mic = micRef.current ?? new MicCapture()
      micRef.current = mic
      mic.onNoteEvent = handleMicNote
      mic.onStats = handleMicStats
      mic.onStatus = setMicStatus
      mic.onError = (e) => setMicError(e.message)
      micDiagRef.current = { frames: 0, voiced: 0, events: 0 }
      ;(window as unknown as { __aeMicDiag?: unknown }).__aeMicDiag
        = micDiagRef.current
      try {
        await mic.start()                // 状态机每会话新建, 无跨会话残留
      } catch (e) {
        setMicError(e instanceof Error ? e.message : String(e))
        return
      }
      lastInputAtRef.current = performance.now()
      micLiveRef.current = null
      setMicLive(null)
    }
    setWsState('connecting')
    const r = await fetch('/api/v1/ensemble/sessions', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ parts: DEMO_PARTS, solo_part: voice, bpm: BPM }),
    })
    if (!r.ok) { setWsState('error'); return }
    const { session_id } = await r.json()
    const ws = new WebSocket(
      `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}` +
      `/api/v1/ensemble/sessions/${session_id}/stream`)
    wsRef.current = ws
    sessionStartRef.current = performance.now()
    // A1/A2: 唯一 observe 发送路径(确定性回放与 MIDI 复用)。会话时钟与
    // tick 同基准(t = 0.1 + 实际经过); 钳制到已发最大 t 之上 — 后端对
    // observe 有严格单调校验(倒退→error 帧), setTimeout/实时 MIDI 交错
    // 时此钳制保证合法
    const sendObserve = (t: number, midi: number | null) => {
      const safeT = Math.max(lastObserveTRef.current + 0.001, t)
      lastObserveTRef.current = safeT
      ws.send(JSON.stringify({ v: 1, type: 'observe', t: safeT, midi }))
    }
    sendObserveRef.current = sendObserve
    let lastTickSent = 0.0
    ws.onmessage = (m) => {
      const f = JSON.parse(m.data) as StateFrame
      if (f.type === 'ready') {
        setWsState('ready')
        setRunning(true)
        // P0.2: 不可变 onset 时间 — 每事件捕获自己的常量
        // observation_time = onset_beats × 60 / BPM(休止/长音天然正确)
        // E: mic 模式下演奏声部由麦克风驱动, 不注入确定性回放 observe
        const part = DEMO_PARTS.find((p) => p.part_id === voice) as Part
        let tickTimer = 0
        if (inputMode === 'replay') {
          part.events.forEach((ev, i) => {
            const obsAt = ev.onset_beats * SPB
            const midiVal = ev.midi
            const obsTime = obsAt + 0.1
            timersRef.current.push(window.setTimeout(() => {
              sendObserve(obsTime, midiVal)    // A1/A2: 复用单调 observe 路径
              void i
            }, obsAt * 1000))
          })
        }
        // tick 由 performance.now() 实际经过时间推导(禁止共享变量累加)
        tickTimer = window.setInterval(() => {
          const elapsed = (performance.now() - sessionStartRef.current) / 1000
          if (elapsed - lastTickSent >= 0.25) {
            lastTickSent = elapsed
            ws.send(JSON.stringify({ v: 1, type: 'tick', t: 0.1 + elapsed }))
          }
        }, 100)
        timersRef.current.push(tickTimer as unknown as number)
        // 自然结束: Align finished → DRAINING → scheduler STOP 帧 →
        // 前端收尾(禁止固定延时强制截断, 评审 P0.2)
      } else if (f.type === 'state' || f.type === 'tick') {
        handleFrame(f as StateFrame)
        if (diagRef.current?.finished && running2.current) {
          clearTimers()
          window.setTimeout(() => stopAll(), 300)   // DRAINING 完成后收尾
        }
      } else if (f.type === 'error') {
        setWsState('error')
      }
    }
    ws.onerror = () => { setWsState('error'); clearTimers() }
    ws.onclose = () => {
      sendObserveRef.current = null       // MIDI observe 通路随连接关闭失效
      micRef.current?.stop()              // E: 断连随停麦克风采集
      // E: 会话中途断连 → 显式错误(自然收尾 close 时 running 已为 false)
      if (running2.current) setMicError('WS 连接中断 — 会话已终止')
      setWsState((prev) => (prev === 'error' ? 'error' : 'idle'))
      clearTimers()
      engineRef.current?.allNotesOff()
      setRunning(false)
    }
  }, [voice, handleFrame, stopAll, inputMode, handleMicNote, handleMicStats])

  const st = frame?.state ?? (wsState === 'ready' ? 'READY' : wsState.toUpperCase())
  const committed = frame?.committed_index ?? -1
  const bpm = frame ? Math.round(BPM * (frame.committed_tempo_ratio || 1)) : BPM
  // A2: MIDI 状态文本 — 不支持/拒绝/无设备显式呈现"MIDI 不可用",
  // 不阻塞"开始自适应合奏"(确定性回放始终可用)
  const selectedName = midiInputs.find((d) => d.id === midiSelected)?.name
  const midiStatusText = (() => {
    switch (midiStatus) {
      case 'idle': return 'MIDI: 未启用'
      case 'requesting': return 'MIDI: 请求权限…'
      case 'unsupported': return 'MIDI 不可用(浏览器不支持 Web MIDI)'
      case 'denied': return 'MIDI 不可用(访问权限被拒绝)'
      case 'no-devices': return 'MIDI 不可用(未检测到输入设备)'
      case 'off': return 'MIDI: 已关闭监听'
      case 'device-lost': return 'MIDI: 设备已断开(等待重连)'
      case 'ready':
        return selectedName ? `MIDI: 已连接 ${selectedName}` : 'MIDI: 已就绪'
      default: return 'MIDI: 未知状态'
    }
  })()

  return (
    <section data-testid="adaptive-ensemble-panel"
             className="mt-8 rounded-xl border border-[color:var(--border-color)] p-4">
      <h2 className="text-lg font-semibold">Adaptive Ensemble · 真实模式</h2>
      <p className="mt-1 text-sm text-[color:var(--text-secondary)]">
        原创 Demo(19 音符: 小提琴 10 / 钢琴 6 / 吉他 3)· 演奏声部
        <select data-testid="ae-voice" value={voice} disabled={running}
                onChange={(e) => setVoice(e.target.value as typeof voice)}
                className="ml-2 rounded bg-[color:var(--bg-secondary)] px-1">
          <option value="violin">小提琴</option>
          <option value="piano">钢琴</option>
          <option value="guitar">吉他</option>
        </select>
        <span className="ml-2 opacity-70">输入</span>
        <select data-testid="ae-input-mode" value={inputMode} disabled={running}
                onChange={(e) => setInputMode(e.target.value as typeof inputMode)}
                className="rounded bg-[color:var(--bg-secondary)] px-1">
          <option value="replay">确定性回放</option>
          <option value="mic">麦克风输入 · 单音旋律</option>
        </select>
        <span className="ml-2 opacity-70">
          {inputMode === 'mic'
            ? '演奏声部由麦克风驱动(单音 YIN 检测, 非多音转录) · 其余声部自适应伴奏'
            : 'v1 = 确定性回放 · 其余声部自适应伴奏'}
        </span>
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button data-testid="ae-start" disabled={running || wsState === 'connecting'}
                onClick={() => void start()}
                className="rounded-lg bg-[color:var(--accent-color)] px-4 py-1.5 font-medium text-white disabled:opacity-40">
          ▶ 开始自适应合奏
        </button>
        <button data-testid="ae-stop" disabled={!running} onClick={() => { stopAll() }}
                className="rounded-lg border px-4 py-1.5 disabled:opacity-40">
          ■ 停止
        </button>
        <span data-testid="ae-ws-state">WS: {wsState}</span>
        <span data-testid="ae-engine-state">
          音频引擎: {engineState}
          {engineRef.current && engineState === 'ready'
            ? ` (${engineRef.current.audioContextState})` : ''}
        </span>
        {engineState === 'error' && engineRef.current?.lastError && (
          <span className="text-red-500">{engineRef.current.lastError}</span>
        )}
        {prefetchWarn && <span className="text-amber-500">{prefetchWarn}</span>}
      </div>
      {/* A2: Web MIDI 输入 — 选择器 + 状态显示; 无设备/不支持时只读降级,
          确定性回放(开始按钮)不依赖 MIDI */}
      <div className="mt-2 flex flex-wrap items-center gap-3 text-sm">
        <span data-testid="ae-midi-state">{midiStatusText}</span>
        <select data-testid="ae-midi-select" value={midiSelected}
                disabled={midiInputs.length === 0}
                onChange={(e) => {
                  setMidiSelected(e.target.value)
                  midiRef.current?.select(e.target.value)
                }}
                className="rounded bg-[color:var(--bg-secondary)] px-1">
          <option value="">— 不使用 MIDI 输入 —</option>
          {midiInputs.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name || d.id}{d.state === 'disconnected' ? '(已断开)' : ''}
            </option>
          ))}
        </select>
        <button data-testid="ae-midi-enable" disabled={midiStatus === 'requesting'}
                onClick={() => void enableMidi()}
                className="rounded-lg border px-3 py-1 disabled:opacity-40">
          启用 MIDI 输入
        </button>
      </div>
      {/* E(V1.0): 麦克风模式状态行 — 状态/实时音高/等待演奏者/显式错误。
          诚实标注: 单音 YIN 检测 ≠ 多音转录(模式选择器已注明"单音旋律") */}
      {inputMode === 'mic' && (
        <div className="mt-2 flex flex-wrap items-center gap-3 text-sm">
          <span data-testid="ae-mic-state">麦克风: {micStatus}</span>
          {micLive && micLive.midi !== null && (
            <span data-testid="ae-mic-live" className="tabular-nums">
              实时音高: {midiToNoteName(Math.round(micLive.midi))}
              ({micLive.midi.toFixed(1)}) · RMS {micLive.rms.toFixed(3)}
            </span>
          )}
          {running && micWaiting && (
            <span data-testid="ae-mic-waiting" className="text-amber-500">
              等待演奏者…
            </span>
          )}
          {micError && (
            <span data-testid="ae-mic-error" className="text-red-500">{micError}</span>
          )}
        </div>
      )}
      <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:grid-cols-4"
          data-testid="ae-state">
        <div>状态: <b>{st}</b></div>
        <div>committed: <b>{committed >= 0 ? committed : '—'}</b></div>
        <div>实时 BPM: <b>{running ? bpm : '—'}</b></div>
        <div>不确定性: <b>{frame ? frame.uncertainty : '—'}</b></div>
        <div>调度器: <b>{frame?.scheduler_state ?? '—'}</b></div>
        <div>pending: <b>{frame ? String(frame.relocalization_pending) : '—'}</b></div>
        <div>活跃声部: <b>{engineRef.current?.activeVoiceCount ?? 0}</b></div>
        <div>帧序号: <b>{frame?.sequence_id ?? '—'}</b></div>
      </dl>
      {wsState === 'error' && (
        <p className="mt-2 text-sm text-red-500">
          后端不可用或连接异常(非模拟)— 可切回下方轻量模式。
        </p>
      )}
    </section>
  )
}
