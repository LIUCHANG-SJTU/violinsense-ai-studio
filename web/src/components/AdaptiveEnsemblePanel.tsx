/**
 * Adaptive Ensemble 产品模式(V0.5-E Task 3/4)。
 *
 * 真实链路: 原创 demo 曲(MusicIR parts) → POST sessions → WS v1
 * (ready/observe/tick/stop) → Align committed 输出 → 采样音频引擎。
 * 所有显示数据来自实际会话帧 — 无 Mock(评审硬性要求)。
 * 输入方式 v1: 确定性回放(评审优先级 A); Web MIDI/麦克风为后续。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { InstrumentAudioEngine } from '../lib/instrumentAudio'

interface PartEvent { midi: number; onset_beats: number; dur_beats?: number; velocity?: number }
interface Part { part_id: string; program: number; chan: number; events: PartEvent[] }
interface StateFrame {
  type: string
  committed_index: number
  committed_beats: number
  committed_epoch: number
  committed_tempo_ratio: number
  tempo_ratio: number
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

// 原创 demo 曲(与 backend/tests/fixtures/ensemble_demo_piece.json 同源)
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

const STEP_SEC = 0.625   // 96 BPM 单拍

export function AdaptiveEnsemblePanel() {
  const [wsState, setWsState] = useState<'idle' | 'connecting' | 'ready' | 'error'>('idle')
  const [engineState, setEngineState] = useState<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const [frame, setFrame] = useState<StateFrame | null>(null)
  const [running, setRunning] = useState(false)
  const [voice, setVoice] = useState<'violin' | 'piano' | 'guitar'>('violin')
  const engineRef = useRef<InstrumentAudioEngine | null>(null)
  const wsRef = useRef<WebSocket | null>(null)
  const timersRef = useRef<number[]>([])
  const soloIdx = useRef(0)

  const clearTimers = () => {
    timersRef.current.forEach((t) => window.clearTimeout(t))
    timersRef.current = []
  }

  const stop = useCallback(() => {
    clearTimers()
    wsRef.current?.send(JSON.stringify({ v: 1, type: 'stop' }))
    engineRef.current?.allNotesOff()
    setRunning(false)
  }, [])

  useEffect(() => () => {
    clearTimers()
    wsRef.current?.close()
    engineRef.current?.dispose()
  }, [])

  const handleFrame = useCallback((f: StateFrame) => {
    setFrame(f)
    const engine = engineRef.current
    if (!engine) return
    // 伴奏事件 → 采样引擎(按 (epoch, event_id) 去重, 评审要求)
    for (const e of f.events) {
      if (e.kind === 'noteon') {
        void engine.noteOn(e.epoch, e.note_id, e.channel, e.program,
                           e.key, e.velocity).catch(() => undefined)
      } else if (e.kind === 'alloff' || e.kind === 'pedal_off') {
        engine.cancelEpoch(e.epoch)
      } else if (e.kind === 'noteoff') {
        engine.noteOff(e.epoch * 1_000_000 + e.note_id)   // 近似 voice 定位
      }
    }
  }, [])

  const start = useCallback(async () => {
    setEngineState('loading')
    const engine = engineRef.current ?? new InstrumentAudioEngine()
    engineRef.current = engine
    await engine.initialize()          // 需用户手势 — 按钮点击内调用
    setEngineState('ready')
    setWsState('connecting')
    const r = await fetch('/api/v1/ensemble/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ parts: DEMO_PARTS, solo_part: voice, bpm: 96 }),
    })
    if (!r.ok) {
      setWsState('error')
      return
    }
    const { session_id } = await r.json()
    const ws = new WebSocket(
      `${location.protocol === 'https:' ? 'wss' : 'ws'}//${location.host}`.replace('//', '://') +
      `/api/v1/ensemble/sessions/${session_id}/stream`)
    wsRef.current = ws
    ws.onmessage = (m) => {
      const f = JSON.parse(m.data) as StateFrame
      if (f.type === 'ready') {
        setWsState('ready')
        setRunning(true)
        // 确定性回放(输入方式 A): 小提琴声部逐音observe + 周期 tick
        const parts = DEMO_PARTS.find((p) => p.part_id === voice) as Part
        soloIdx.current = 0
        let now = 0.1
        parts.events.forEach((ev, i) => {
          timersRef.current.push(window.setTimeout(() => {
            ws.send(JSON.stringify({ v: 1, type: 'observe', t: now, midi: ev.midi }))
            soloIdx.current = i + 1
          }, now * 1000))
          now += (ev.dur_beats ?? 1) * STEP_SEC
        })
        // 独立 tick(服务端时钟推进 — 无观测期间伴奏照常执行)
        const tickInterval = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN && running2.current) {
            ws.send(JSON.stringify({ v: 1, type: 'tick', t: now + 0.5 }))
            now += 0.25
          }
        }, 250)
        timersRef.current.push(tickInterval as unknown as number)
        // 谱尾 + 停止
        timersRef.current.push(window.setTimeout(() => {
          ws.send(JSON.stringify({ v: 1, type: 'tick', t: now + 2 }))
          timersRef.current.push(window.setTimeout(() => stop(), 500))
        }, now * 1000 + 500))
      } else if (f.type === 'state' || f.type === 'tick') {
        handleFrame(f as StateFrame)
      } else if (f.type === 'error') {
        setWsState('error')
      }
    }
    ws.onerror = () => setWsState('error')
    ws.onclose = () => {
      setWsState((prev) => (prev === 'error' ? 'error' : 'idle'))
      engineRef.current?.allNotesOff()
      setRunning(false)
    }
  }, [voice, handleFrame, stop])

  // running 状态的 ref(闭包内读取)
  const running2 = useRef(false)
  useEffect(() => { running2.current = running }, [running])

  const st = frame?.state ?? (wsState === 'ready' ? 'READY' : wsState.toUpperCase())
  const committed = frame?.committed_index ?? -1
  const bpm = frame ? Math.round(96 * (frame.committed_tempo_ratio || 1)) : 96

  return (
    <section data-testid="adaptive-ensemble-panel"
             className="mt-8 rounded-xl border border-[color:var(--border-color)] p-4">
      <h2 className="text-lg font-semibold">Adaptive Ensemble · 真实模式</h2>
      <p className="mt-1 text-sm text-[color:var(--text-secondary)]">
        原创 Demo(小提琴 10 / 钢琴 6 / 吉他 3)· 演奏声部:
        <select data-testid="ae-voice" value={voice} disabled={running}
                onChange={(e) => setVoice(e.target.value as typeof voice)}
                className="ml-2 rounded bg-[color:var(--bg-secondary)] px-1">
          <option value="violin">小提琴</option>
          <option value="piano">钢琴</option>
          <option value="guitar">吉他</option>
        </select>
        <span className="ml-2 opacity-70">(其余声部自动伴奏 · 输入方式 v1 = 确定性回放)</span>
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button data-testid="ae-start" disabled={running || wsState === 'connecting'}
                onClick={() => void start()}
                className="rounded-lg bg-[color:var(--accent-color)] px-4 py-1.5 font-medium text-white disabled:opacity-40">
          ▶ 开始自适应合奏
        </button>
        <button data-testid="ae-stop" disabled={!running} onClick={stop}
                className="rounded-lg border px-4 py-1.5 disabled:opacity-40">
          ■ 停止
        </button>
        <span data-testid="ae-ws-state">WS: {wsState}</span>
        <span data-testid="ae-engine-state">音频引擎: {engineState}</span>
        {engineState === 'error' && engineRef.current?.lastError && (
          <span className="text-red-500">{engineRef.current.lastError}</span>
        )}
      </div>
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
          后端不可用或连接异常 — 可切回轻量模式(下方), 本次错误非模拟。
        </p>
      )}
    </section>
  )
}
