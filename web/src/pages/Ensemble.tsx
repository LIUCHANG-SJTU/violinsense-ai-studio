import { useEffect, useMemo, useRef, useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { useI18n } from '../i18n'
import { detectPitchYIN, hzToMidi, midiToNoteName, studioSynth } from '../lib/audioEngine'
import { CausalFollowerTS, type AlignmentStepTS } from '../lib/musicir'
import { useStudio } from '../lib/studioStore'
import { AdaptiveEnsemblePanel } from '../components/AdaptiveEnsemblePanel'

type FollowMode = 'manual_trigger' | 'synthetic_playback' | 'real_mic'

export function Ensemble() {
  const { lang } = useI18n()
  const { activeScore } = useStudio()

  const events = useMemo(
    () => (activeScore.parts[0]?.events ?? []).filter((e) => e.kind === 'note' && e.midi !== null),
    [activeScore],
  )

  const [mode, setMode] = useState<FollowMode>('manual_trigger')
  const [accompanimentVol, setAccompanimentVol] = useState(0.55)
  const [metronomeOn, setMetronomeOn] = useState(false)
  const [loopSection, setLoopSection] = useState(false)
  const [steps, setSteps] = useState<AlignmentStepTS[]>([])
  const [cursor, setCursor] = useState(0)
  const [micListening, setMicListening] = useState(false)
  const [micErr, setMicErr] = useState('')
  const [autoRunning, setAutoRunning] = useState(false)

  const followerRef = useRef<CausalFollowerTS>(new CausalFollowerTS(events, activeScore.tempo_bpm))
  const t0Ref = useRef<number>(performance.now())
  const synthTimersRef = useRef<number[]>([])
  const micStreamRef = useRef<MediaStream | null>(null)
  const micCtxRef = useRef<AudioContext | null>(null)
  const micRafRef = useRef<number | null>(null)
  const lastMicMidiRef = useRef<number | null>(null)
  const lastMicTimeRef = useRef<number>(0)

  useEffect(() => {
    resetFollower()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeScore])

  useEffect(() => {
    if (!metronomeOn) return
    const bpm = steps[0]?.adapted_bpm ?? activeScore.tempo_bpm
    let beat = 0
    const id = window.setInterval(() => {
      studioSynth.playClick(beat % 4 === 0)
      beat++
    }, Math.round((60 / Math.max(40, bpm)) * 1000))
    return () => window.clearInterval(id)
  }, [metronomeOn, steps, activeScore.tempo_bpm])

  useEffect(() => {
    return () => {
      stopAll()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function stopSynthetic() {
    synthTimersRef.current.forEach((t) => window.clearTimeout(t))
    synthTimersRef.current = []
    setAutoRunning(false)
  }

  function stopMicFollow() {
    if (micRafRef.current) cancelAnimationFrame(micRafRef.current)
    micStreamRef.current?.getTracks().forEach((tr) => tr.stop())
    micStreamRef.current = null
    if (micCtxRef.current) {
      void micCtxRef.current.close()
      micCtxRef.current = null
    }
    setMicListening(false)
  }

  function stopAll() {
    stopSynthetic()
    stopMicFollow()
  }

  function resetFollower() {
    stopAll()
    followerRef.current = new CausalFollowerTS(events, activeScore.tempo_bpm)
    t0Ref.current = performance.now()
    setSteps([])
    setCursor(0)
  }

  function feedObservation(midi: number | null, playSolo = true) {
    const elapsed = (performance.now() - t0Ref.current) / 1000
    if (midi !== null && playSolo) {
      studioSynth.playNote(midi, 0.45, 'violin', 0.6)
    }
    const res = followerRef.current.step(elapsed, midi)
    if (res.chord_midis.length > 0 && accompanimentVol > 0.02) {
      studioSynth.playChord(
        res.chord_midis,
        0.7,
        (res.state === 'wrong_note' ? 0.25 : 0.65) * accompanimentVol,
      )
    }
    setCursor(res.score_index)
    setSteps((prev) => [res, ...prev.slice(0, 15)])

    if (loopSection && res.score_index >= events.length - 1) {
      followerRef.current.reset()
      setCursor(0)
    }
  }

  function runSyntheticTest() {
    resetFollower()
    setAutoRunning(true)
    const secPerBeat = 60 / Math.max(40, activeScore.tempo_bpm)
    events.forEach((ev, idx) => {
      // Introduce one deliberate wrong note at step 4 and rubato slowdown in middle to verify recovery
      const rubatoFactor = idx >= 6 && idx <= 10 ? 1.25 : 1.0
      const delayMs = idx * secPerBeat * 850 * rubatoFactor
      const t = window.setTimeout(() => {
        const midi = idx === 4 && ev.midi !== null ? ev.midi + 1 : ev.midi
        feedObservation(midi, true)
        if (idx === events.length - 1) setAutoRunning(false)
      }, delayMs)
      synthTimersRef.current.push(t)
    })
  }

  async function startMicFollow() {
    setMicErr('')
    stopAll()
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      })
      const AC =
        window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      const ctx = new AC()
      const src = ctx.createMediaStreamSource(stream)
      const analyser = ctx.createAnalyser()
      analyser.fftSize = 2048
      src.connect(analyser)

      micStreamRef.current = stream
      micCtxRef.current = ctx
      setMicListening(true)
      const buf = new Float32Array(analyser.fftSize)

      const loop = () => {
        if (!micCtxRef.current) return
        analyser.getFloatTimeDomainData(buf)
        const { f0, confidence } = detectPitchYIN(buf, ctx.sampleRate, { minHz: 150, maxHz: 1600 })
        const now = performance.now()
        if (f0 && confidence > 0.72) {
          const midi = Math.round(hzToMidi(f0))
          if (midi !== lastMicMidiRef.current || now - lastMicTimeRef.current > 420) {
            lastMicMidiRef.current = midi
            lastMicTimeRef.current = now
            feedObservation(midi, false)
          }
        }
        micRafRef.current = requestAnimationFrame(loop)
      }
      micRafRef.current = requestAnimationFrame(loop)
    } catch {
      setMicErr(
        lang === 'zh'
          ? '无法开启麦克风。请授予权限，或切换到「手动触发测试 / 合成回放测试」验证因果跟随状态机。'
          : 'Microphone unavailable. Grant browser permission or use Manual Trigger / Synthetic Playback test mode.',
      )
    }
  }

  const latest = steps[0] ?? null
  const expectedEvent = events[Math.min(cursor, Math.max(0, events.length - 1))]

  const stateBadgeClass =
    latest?.state === 'safety_pause'
      ? 'border-error-red/50 bg-error-red/15 text-error'
      : latest?.state === 'wrong_note'
        ? 'border-amber-glow/50 bg-amber-glow/15 text-amber-glow'
        : latest?.state === 'recovered'
          ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-400'
          : 'border-primary-container/50 bg-primary-container/15 text-primary'

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline-lg text-2xl text-on-surface sm:text-3xl">
            {lang === 'zh' ? '实时跟谱与自适应伴奏合奏室' : 'Live Score-Following Ensemble'}
          </h1>
          <p className="mt-1 text-sm text-on-surface-variant">
            {lang === 'zh'
              ? 'ViolinSense-Align 因果在线对齐状态机：实时速度跟踪、拍点相位、错音容错与高不确定度安全暂停 (Safety Pause)'
              : 'ViolinSense-Align causal score follower: adaptive tempo, beat phase, wrong-note resilience & high-uncertainty safety pause'}
          </p>
        </div>
        <CapabilityTag status="tested" />
      </header>

      {/* Honest Mode Separation Banner */}
      <div className="studio-surface rounded-xl border-l-4 border-l-amber-glow p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-2">
            {(
              [
                {
                  id: 'manual_trigger',
                  label: lang === 'zh' ? '1. 手动音符触发测试' : '1. Manual Note Trigger Test',
                },
                {
                  id: 'synthetic_playback',
                  label: lang === 'zh' ? '2. 合成乐句回放测试' : '2. Synthetic Score Test',
                },
                {
                  id: 'real_mic',
                  label: lang === 'zh' ? '3. 真实麦克风实时跟谱' : '3. Real Microphone Following',
                },
              ] as const
            ).map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => {
                  stopAll()
                  setMode(m.id)
                }}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                  mode === m.id
                    ? 'bg-primary-container text-on-primary-fixed'
                    : 'border border-outline-variant/50 text-silver-meta hover:text-on-surface'
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>
          <button type="button" onClick={resetFollower} className="btn-secondary py-1.5 text-xs">
            <Icon name="restart_alt" className="text-[16px]" />
            <span>{lang === 'zh' ? '重置游标' : 'Reset'}</span>
          </button>
        </div>
        <p className="mt-2.5 text-xs text-on-surface-variant">
          {mode === 'real_mic'
            ? lang === 'zh'
              ? '当前为【真实麦克风模式】：通过 Web Audio YIN 实时检测你的乐器音高并驱动钢琴伴奏。建议佩戴耳机以避免伴奏串音进入麦克风。'
              : 'Active: Real Microphone Following via browser YIN pitch tracking. Headphones are recommended to avoid accompaniment bleed.'
            : lang === 'zh'
              ? '诚实标注：当前处于【状态机验证模式（手动触发/合成测试）】，用于检验错音、跳音、停顿与安全暂停算法，不代表真实声学房间麦克风延迟测试。'
              : 'Honest Notice: Manual Trigger and Synthetic Playback test the ViolinSense-Align state machine logic — they do NOT substitute for real-room acoustic mic benchmarks.'}
        </p>
      </div>

      {/* Live Telemetry Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="studio-surface rounded-xl p-4">
          <div className="text-[11px] text-silver-meta">{lang === 'zh' ? '状态机' : 'State'}</div>
          <div className="mt-1.5">
            <span className={`inline-block rounded-md border px-2 py-0.5 text-xs font-semibold ${stateBadgeClass}`}>
              {latest?.state ?? 'ready'}
            </span>
          </div>
        </div>
        <div className="studio-surface rounded-xl p-4">
          <div className="text-[11px] text-silver-meta">{lang === 'zh' ? '自适应速度' : 'Adapted BPM'}</div>
          <div className="tabular-metrics mt-1 text-xl font-bold text-on-surface">
            {latest?.adapted_bpm ?? activeScore.tempo_bpm}
            <span className="ml-1 text-xs font-normal text-silver-meta">
              ({(latest?.tempo_ratio ?? 1).toFixed(2)}×)
            </span>
          </div>
        </div>
        <div className="studio-surface rounded-xl p-4">
          <div className="text-[11px] text-silver-meta">{lang === 'zh' ? '拍点相位' : 'Beat Phase'}</div>
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-outline-variant/40">
            <div
              className="h-full bg-primary-container transition-all"
              style={{ width: `${Math.round((latest?.beat_phase ?? 0) * 100)}%` }}
            />
          </div>
          <div className="tabular-metrics mt-1 text-[11px] text-silver-meta">
            {Math.round((latest?.beat_phase ?? 0) * 100)}%
          </div>
        </div>
        <div className="studio-surface rounded-xl p-4">
          <div className="text-[11px] text-silver-meta">{lang === 'zh' ? '对齐不确定度' : 'Uncertainty'}</div>
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-outline-variant/40">
            <div
              className={`h-full transition-all ${
                (latest?.uncertainty ?? 0) >= 0.7 ? 'bg-error-red' : 'bg-amber-glow'
              }`}
              style={{ width: `${Math.round((latest?.uncertainty ?? 0) * 100)}%` }}
            />
          </div>
          <div className="tabular-metrics mt-1 text-[11px] text-silver-meta">
            {Math.round((latest?.uncertainty ?? 0) * 100)}%
          </div>
        </div>
        <div className="studio-surface rounded-xl p-4">
          <div className="text-[11px] text-silver-meta">{lang === 'zh' ? '期望目标音' : 'Expected Note'}</div>
          <div className="tabular-metrics mt-1 text-xl font-bold text-primary">
            {expectedEvent?.pitch_name ?? '—'}
          </div>
        </div>
      </div>

      {/* Interactive Score Cursor Track */}
      <div className="studio-surface rounded-xl p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-on-surface">
            {activeScore.title} ({events.length} notes)
          </h2>
          <div className="flex flex-wrap items-center gap-4 text-xs text-silver-meta">
            <label className="flex items-center gap-1.5">
              <span>{lang === 'zh' ? '伴奏音量' : 'Accomp Vol'}</span>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={accompanimentVol}
                onChange={(e) => setAccompanimentVol(Number(e.target.value))}
                className="w-20 accent-primary-container"
              />
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={metronomeOn}
                onChange={(e) => setMetronomeOn(e.target.checked)}
                className="accent-amber-glow"
              />
              <span>{lang === 'zh' ? '节拍器' : 'Metronome'}</span>
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={loopSection}
                onChange={(e) => setLoopSection(e.target.checked)}
                className="accent-primary-container"
              />
              <span>{lang === 'zh' ? '段落循环' : 'Loop'}</span>
            </label>
          </div>
        </div>

        <div className="studio-inset flex flex-wrap gap-1.5 rounded-xl p-4">
          {events.map((ev, idx) => (
            <div
              key={ev.event_id}
              className={`rounded-lg border px-2.5 py-1.5 text-xs transition-all ${
                idx === cursor
                  ? 'scale-105 border-primary-container bg-primary-container font-bold text-on-primary-fixed'
                  : idx < cursor
                    ? 'border-outline-variant/40 bg-graphite-surface text-silver-meta opacity-65'
                    : 'border-outline-variant/60 bg-graphite-surface text-on-surface'
              }`}
            >
              <div>{ev.pitch_name}</div>
              <div className="text-[10px] opacity-75">M{ev.measure}</div>
            </div>
          ))}
        </div>

        {/* Mode-specific Controls */}
        <div className="mt-4 flex flex-wrap items-center gap-2.5">
          {mode === 'manual_trigger' && (
            <>
              <button
                type="button"
                onClick={() => expectedEvent?.midi && feedObservation(expectedEvent.midi, true)}
                className="btn-primary text-xs"
              >
                <Icon name="check_circle" className="text-[16px]" />
                <span>
                  {lang === 'zh'
                    ? `触发正确目标音 (${expectedEvent?.pitch_name ?? '—'})`
                    : `Trigger Expected (${expectedEvent?.pitch_name ?? '—'})`}
                </span>
              </button>
              <button
                type="button"
                onClick={() => feedObservation((expectedEvent?.midi ?? 69) + 1, true)}
                className="btn-amber text-xs"
              >
                <Icon name="warning" className="text-[16px]" />
                <span>{lang === 'zh' ? '模拟错音 (+1 半音)' : 'Inject Wrong Note (+1st)'}</span>
              </button>
              <button
                type="button"
                onClick={() => feedObservation(null, false)}
                className="btn-secondary text-xs"
              >
                <Icon name="pause" className="text-[16px]" />
                <span>{lang === 'zh' ? '模拟演奏停顿' : 'Inject Pause'}</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  const skipEv = events[Math.min(events.length - 1, cursor + 2)]
                  if (skipEv?.midi) feedObservation(skipEv.midi, true)
                }}
                className="btn-secondary text-xs"
              >
                <Icon name="fast_forward" className="text-[16px]" />
                <span>{lang === 'zh' ? '模拟跳音 (+2 音)' : 'Inject Skip (+2)'}</span>
              </button>
            </>
          )}

          {mode === 'synthetic_playback' && (
            <button
              type="button"
              onClick={autoRunning ? stopSynthetic : runSyntheticTest}
              className="btn-primary text-xs"
            >
              <Icon name={autoRunning ? 'stop' : 'play_arrow'} className="text-[16px]" />
              <span>
                {autoRunning
                  ? lang === 'zh'
                    ? '停止合成测试'
                    : 'Stop Synthetic Test'
                  : lang === 'zh'
                    ? '运行合成弹性速度 + 错音恢复测试'
                    : 'Run Synthetic Rubato + Wrong-Note Test'}
              </span>
            </button>
          )}

          {mode === 'real_mic' && (
            <button
              type="button"
              onClick={micListening ? stopMicFollow : () => void startMicFollow()}
              className={micListening ? 'btn-amber text-xs' : 'btn-primary text-xs'}
            >
              <Icon name={micListening ? 'mic_off' : 'mic'} className="text-[16px]" />
              <span>
                {micListening
                  ? lang === 'zh'
                    ? '停止实时麦克风跟谱'
                    : 'Stop Mic Following'
                  : lang === 'zh'
                    ? '开启真实麦克风实时跟谱'
                    : 'Start Real Microphone Following'}
              </span>
            </button>
          )}
        </div>

        {micErr && (
          <div className="mt-3 rounded-lg border border-error-red/40 bg-error-red/10 px-3.5 py-2 text-xs text-error">
            {micErr}
          </div>
        )}
      </div>

      {/* Event Log */}
      <div className="studio-surface rounded-xl p-5">
        <h3 className="text-sm font-semibold text-on-surface">
          {lang === 'zh' ? '因果对齐状态日志' : 'Causal Alignment Trace'}
        </h3>
        {steps.length === 0 ? (
          <p className="mt-2 text-xs text-silver-meta">
            {lang === 'zh'
              ? '尚无对齐事件。点击上方控制按钮或开启麦克风开始跟随。'
              : 'No events yet. Trigger a note, run the synthetic test, or start live microphone following.'}
          </p>
        ) : (
          <div className="mt-3 space-y-1.5">
            {steps.map((st, idx) => (
              <div
                key={`${st.obs_time_sec}-${idx}`}
                className="studio-inset flex flex-wrap items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs"
              >
                <span className="text-on-surface">{lang === 'zh' ? st.note_zh : st.note_en}</span>
                <span className="tabular-metrics text-[11px] text-silver-meta">
                  {st.obs_midi !== null ? midiToNoteName(st.obs_midi) : 'silence'} · {st.state} ·{' '}
                  {st.adapted_bpm} BPM
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
      <AdaptiveEnsemblePanel />
    </div>
  )
}
