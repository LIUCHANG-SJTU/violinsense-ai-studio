import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { CommandPalette, type CommandItem } from '../components/shell/CommandPalette'
import { useI18n } from '../i18n'
import {
  analyzeAudioBuffer,
  centsDiff,
  detectPitchYIN,
  hzToMidi,
  midiToHz,
  midiToNoteName,
  studioSynth,
} from '../lib/audioEngine'
import { encodeWavBlob, extractWaveformPeaks } from '../lib/audioExport'
import {
  GUITAR_CHORDS,
  GUITAR_TUNINGS,
  greedyGuitarFingeringTS,
  optimizeGuitarFingeringTS,
  type GuitarChordDiagram,
} from '../lib/musicir'
import { useStudio } from '../lib/studioStore'

type Tab = 'violin' | 'piano' | 'guitar'

const VIOLIN_STRINGS = [
  { name: 'G3', midi: 55, hz: 196.0 },
  { name: 'D4', midi: 62, hz: 293.66 },
  { name: 'A4', midi: 69, hz: 440.0 },
  { name: 'E5', midi: 76, hz: 659.25 },
]

const PIANO_KEYS = Array.from({ length: 25 }, (_, i) => {
  const midi = 60 + i // C4 to C6
  const name = midiToNoteName(midi)
  return { midi, name, isBlack: name.includes('#') }
})

const NOTE_PC = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']

function recognizeChord(midis: number[]): string {
  const pcs = [...new Set(midis.map((m) => ((m % 12) + 12) % 12))].sort((a, b) => a - b)
  if (pcs.length === 0) return '—'
  if (pcs.length === 1) return NOTE_PC[pcs[0]]
  if (pcs.length === 2) {
    const iv = (pcs[1] - pcs[0] + 12) % 12
    const ivNames: Record<number, string> = {
      3: 'm3',
      4: 'M3',
      5: 'P4',
      7: 'P5',
      9: 'M6',
    }
    return `${NOTE_PC[pcs[0]]} + ${NOTE_PC[pcs[1]]} (${ivNames[iv] ?? `${iv}st`})`
  }
  const templates: Array<{ suffix: string; ivs: number[] }> = [
    { suffix: ' Major', ivs: [0, 4, 7] },
    { suffix: ' Minor', ivs: [0, 3, 7] },
    { suffix: ' Dim', ivs: [0, 3, 6] },
    { suffix: ' Aug', ivs: [0, 4, 8] },
    { suffix: '7', ivs: [0, 4, 7, 10] },
    { suffix: ' Maj7', ivs: [0, 4, 7, 11] },
    { suffix: ' Min7', ivs: [0, 3, 7, 10] },
  ]
  for (const root of pcs) {
    const rel = pcs.map((p) => (p - root + 12) % 12).sort((a, b) => a - b)
    for (const tpl of templates) {
      if (tpl.ivs.every((x) => rel.includes(x))) {
        return `${NOTE_PC[root]}${tpl.suffix}`
      }
    }
  }
  return pcs.map((p) => NOTE_PC[p]).join(' · ')
}

function ChordDiagramSvg({ chord }: { chord: GuitarChordDiagram }) {
  return (
    <svg viewBox="0 0 110 122" className="h-28 w-24">
      {/* Nut */}
      <line x1="16" y1="22" x2="94" y2="22" stroke="currentColor" strokeWidth="3.2" />
      {/* 4 Frets */}
      {[1, 2, 3, 4].map((f) => (
        <line
          key={f}
          x1="16"
          y1={22 + f * 20}
          x2="94"
          y2={22 + f * 20}
          stroke="currentColor"
          strokeOpacity="0.28"
          strokeWidth="1"
        />
      ))}
      {/* 6 Strings */}
      {[0, 1, 2, 3, 4, 5].map((s) => {
        const x = 16 + s * 15.6
        const fr = chord.frets[s]
        return (
          <g key={s}>
            <line x1={x} y1="22" x2={x} y2="102" stroke="currentColor" strokeOpacity="0.45" strokeWidth="1.2" />
            {fr === 'x' && (
              <text x={x} y="14" textAnchor="middle" fontSize="11" fill="var(--vs-danger)" fontWeight="700">
                ×
              </text>
            )}
            {fr === 0 && (
              <circle cx={x} cy="11" r="4" fill="none" stroke="var(--vs-teal)" strokeWidth="1.6" />
            )}
            {typeof fr === 'number' && fr > 0 && (
              <>
                <circle cx={x} cy={22 + (fr - 0.5) * 20} r="6.2" fill="var(--vs-champagne)" />
                {chord.fingers[s] && (
                  <text
                    x={x}
                    y={22 + (fr - 0.5) * 20 + 3.5}
                    textAnchor="middle"
                    fontSize="9"
                    fill="var(--vs-champagne-fg)"
                    fontWeight="700"
                  >
                    {chord.fingers[s]}
                  </text>
                )}
              </>
            )}
          </g>
        )
      })}
    </svg>
  )
}

export function Practice() {
  const { lang } = useI18n()
  const navigate = useNavigate()
  const { addLocalAnalysis, setLatestEvidence, saveTrackToLibrary, practiceRecords, playTrack } =
    useStudio()
  const [tab, setTab] = useState<Tab>('violin')

  // --- Violin State (Live YIN + Vibrato + Metronome + Long-Tone + Recording) ---
  const [a4Hz, setA4Hz] = useState(440)
  const [targetNote, setTargetNote] = useState('A4')
  const [micActive, setMicActive] = useState(false)
  const [micError, setMicError] = useState('')
  const [liveHz, setLiveHz] = useState<number | null>(null)
  const [liveNote, setLiveNote] = useState<string>('—')
  const [liveCents, setLiveCents] = useState<number | null>(null)
  const [liveRms, setLiveRms] = useState(0)
  const [liveVibRate, setLiveVibRate] = useState<number | null>(null)
  const [liveVibExtent, setLiveVibExtent] = useState<number | null>(null)
  const [longToneScore, setLongToneScore] = useState<number | null>(null)
  const [recording, setRecording] = useState(false)
  const [recSec, setRecSec] = useState(0)

  // Metronome
  const [metroBpm, setMetroBpm] = useState(84)
  const [metroOn, setMetroOn] = useState(false)
  const [metroBeat, setMetroBeat] = useState(0)

  const streamRef = useRef<MediaStream | null>(null)
  const ctxRef = useRef<AudioContext | null>(null)
  const rafRef = useRef<number | null>(null)
  const recTimerRef = useRef<number | null>(null)
  const recordedChunksRef = useRef<Float32Array[]>([])
  const recordingFlagRef = useRef(false)
  const centsHistoryRef = useRef<Array<{ t: number; c: number }>>([])

  // --- Piano State (Web MIDI + Sustain Pedal + Piano Roll + Chord + L/R Split) ---
  const [midiStatus, setMidiStatus] = useState<'idle' | 'connected' | 'unsupported' | 'denied'>('idle')
  const [midiDeviceName, setMidiDeviceName] = useState('')
  const [activeMidiNotes, setActiveMidiNotes] = useState<number[]>([])
  const [sustainPedal, setSustainPedal] = useState(false)
  const [handDrill, setHandDrill] = useState<'both' | 'left' | 'right'>('both')
  const [pianoRoll, setPianoRoll] = useState<Array<{ id: number; midi: number; name: string; ts: number }>>([])
  const rollSeqRef = useRef(0)

  // --- Guitar State (Tunings + Capo + Chord Diagrams + Viterbi DP vs Greedy) ---
  const [tuningKey, setTuningKey] = useState<string>('standard')
  const [capo, setCapo] = useState<number>(0)
  const [guitarNotes, setGuitarNotes] = useState<number[]>([52, 59, 64, 67, 71, 67, 64, 59])
  const [guitarAlgo, setGuitarAlgo] = useState<'viterbi' | 'greedy'>('viterbi')
  const [activeStepIdx, setActiveStepIdx] = useState<number>(0)
  const [selectedChord, setSelectedChord] = useState<GuitarChordDiagram>(GUITAR_CHORDS[0])

  const dpResult = useMemo(
    () => optimizeGuitarFingeringTS(guitarNotes, 19, tuningKey, capo),
    [guitarNotes, tuningKey, capo],
  )
  const greedyResult = useMemo(
    () => greedyGuitarFingeringTS(guitarNotes, 19, tuningKey, capo),
    [guitarNotes, tuningKey, capo],
  )
  const shownGuitar = guitarAlgo === 'viterbi' ? dpResult : greedyResult
  const currentTuningMidis = GUITAR_TUNINGS[tuningKey]?.openMidis ?? GUITAR_TUNINGS.standard.openMidis

  // Metronome scheduler
  useEffect(() => {
    if (!metroOn) return
    let beat = 0
    studioSynth.playClick(true)
    setMetroBeat(1)
    const id = window.setInterval(() => {
      beat = (beat + 1) % 4
      setMetroBeat(beat + 1)
      studioSynth.playClick(beat === 0)
    }, Math.round((60 / metroBpm) * 1000))
    return () => window.clearInterval(id)
  }, [metroOn, metroBpm])

  function stopMic() {
    recordingFlagRef.current = false
    setRecording(false)
    if (recTimerRef.current) window.clearInterval(recTimerRef.current)
    if (rafRef.current) cancelAnimationFrame(rafRef.current)
    streamRef.current?.getTracks().forEach((tr) => tr.stop())
    streamRef.current = null
    if (ctxRef.current) {
      void ctxRef.current.close()
      ctxRef.current = null
    }
    setMicActive(false)
  }

  useEffect(() => {
    return () => stopMic()
  }, [])

  async function startMic() {
    setMicError('')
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

      const processor = ctx.createScriptProcessor(2048, 1, 1)
      src.connect(processor)
      processor.connect(ctx.destination)
      processor.onaudioprocess = (ev) => {
        if (recordingFlagRef.current) {
          recordedChunksRef.current.push(new Float32Array(ev.inputBuffer.getChannelData(0)))
        }
      }

      streamRef.current = stream
      ctxRef.current = ctx
      centsHistoryRef.current = []
      setMicActive(true)

      const buf = new Float32Array(analyser.fftSize)
      const loop = () => {
        if (!ctxRef.current) return
        analyser.getFloatTimeDomainData(buf)
        const { f0, rms } = detectPitchYIN(buf, ctx.sampleRate, { minHz: 110, maxHz: 1800 })
        setLiveRms(rms)
        if (f0) {
          const midiFloat = hzToMidi(f0, a4Hz)
          const nearest = Math.round(midiFloat)
          const c = centsDiff(f0, midiToHz(nearest, a4Hz))
          setLiveHz(f0)
          setLiveNote(midiToNoteName(nearest))
          setLiveCents(c)

          const nowSec = performance.now() / 1000
          centsHistoryRef.current.push({ t: nowSec, c })
          centsHistoryRef.current = centsHistoryRef.current.filter((x) => nowSec - x.t <= 2.2)

          if (centsHistoryRef.current.length >= 22) {
            const vals = centsHistoryRef.current.map((x) => x.c)
            const mean = vals.reduce((a, b) => a + b, 0) / vals.length
            const std = Math.sqrt(vals.reduce((acc, v) => acc + (v - mean) ** 2, 0) / vals.length)
            setLongToneScore(Math.max(0, Math.min(100, Math.round(100 - std * 2.4))))

            // Lightweight live vibrato check
            const det = vals.map((v) => v - mean)
            const sorted = [...det].sort((a, b) => a - b)
            const ext = sorted[Math.floor(0.95 * (sorted.length - 1))] - sorted[Math.floor(0.05 * (sorted.length - 1))]
            let zc = 0
            for (let i = 1; i < det.length; i++) {
              if ((det[i - 1] <= 0 && det[i] > 0) || (det[i - 1] >= 0 && det[i] < 0)) zc++
            }
            const span = Math.max(0.25, centsHistoryRef.current[centsHistoryRef.current.length - 1].t - centsHistoryRef.current[0].t)
            const rate = zc / 2 / span
            if (ext >= 14 && rate >= 3.5 && rate <= 8.5) {
              setLiveVibRate(Number(rate.toFixed(1)))
              setLiveVibExtent(Number(ext.toFixed(0)))
            } else {
              setLiveVibRate(null)
              setLiveVibExtent(null)
            }
          }
        } else {
          setLiveHz(null)
          setLiveCents(null)
        }
        rafRef.current = requestAnimationFrame(loop)
      }
      rafRef.current = requestAnimationFrame(loop)
    } catch {
      setMicError(
        lang === 'zh'
          ? '无法访问麦克风。请授予浏览器麦克风权限，或使用「音频分析」上传本地 WAV/MP3 文件。'
          : 'Microphone access denied or unavailable. Grant browser mic permission or upload a WAV/MP3 file in Analysis.',
      )
    }
  }

  function startRecordingTake() {
    if (!micActive) return
    recordedChunksRef.current = []
    recordingFlagRef.current = true
    setRecording(true)
    setRecSec(0)
    recTimerRef.current = window.setInterval(() => setRecSec((s) => s + 1), 1000)
  }

  async function stopAndAnalyzeTake() {
    recordingFlagRef.current = false
    setRecording(false)
    if (recTimerRef.current) window.clearInterval(recTimerRef.current)
    const ctx = ctxRef.current
    const chunks = recordedChunksRef.current
    if (!ctx || !chunks.length) return

    const totalLen = chunks.reduce((acc, c) => acc + c.length, 0)
    const merged = new Float32Array(totalLen)
    let offset = 0
    for (const c of chunks) {
      merged.set(c, offset)
      offset += c.length
    }
    const audioBuf = ctx.createBuffer(1, merged.length, ctx.sampleRate)
    audioBuf.copyToChannel(merged, 0)

    const analysis = analyzeAudioBuffer({
      buffer: audioBuf,
      title: lang === 'zh' ? `小提琴实时录音 (${targetNote})` : `Violin Live Take (${targetNote})`,
      targetNote,
      recordingType: 'single_note',
      a4Hz,
      sourceName: 'Live Microphone Recording (Browser YIN)',
    })
    addLocalAnalysis(analysis)

    // Also save playable PCM WAV directly into persistent IndexedDB Track Library!
    const wavBlob = encodeWavBlob(audioBuf)
    const track = {
      id: `rec_${analysis.sample_id}`,
      title: analysis.title,
      artist: 'Local Violin Practice',
      sourceType: 'recorded_take' as const,
      bpm: metroBpm,
      musicKey: targetNote,
      durationSec: Number(audioBuf.duration.toFixed(2)),
      lyrics: analysis.feedback.en,
      tags: ['violin', targetNote, 'practice'],
      folder: 'Practice Takes',
      favorite: false,
      waveform: extractWaveformPeaks(audioBuf, 56),
      mimeType: 'audio/wav',
      audioBlob: wavBlob,
      createdAt: new Date().toISOString(),
    }
    await saveTrackToLibrary(track)
    playTrack(track)
    navigate(`/analysis/${analysis.sample_id}`)
  }

  // --- Web MIDI Connection ---
  async function connectWebMidi() {
    const nav = navigator as Navigator & {
      requestMIDIAccess?: () => Promise<{
        inputs: Map<
          string,
          {
            name?: string
            onmidimessage: ((ev: { data: Uint8Array | null }) => void) | null
          }
        >
      }>
    }
    if (!nav.requestMIDIAccess) {
      setMidiStatus('unsupported')
      return
    }
    try {
      const access = await nav.requestMIDIAccess()
      const names: string[] = []
      access.inputs.forEach((input) => {
        names.push(input.name || 'MIDI Keyboard')
        input.onmidimessage = (msg) => {
          if (!msg.data || msg.data.length < 3) return
          const status = msg.data[0]
          const data1 = msg.data[1]
          const data2 = msg.data[2]
          const cmd = status & 0xf0
          if (cmd === 0xb0 && data1 === 64) {
            setSustainPedal(data2 >= 64)
            return
          }
          if (cmd === 0x90 && data2 > 0) {
            triggerPianoKey(data1, data2 / 127)
          } else if (cmd === 0x80 || (cmd === 0x90 && data2 === 0)) {
            setActiveMidiNotes((prev) => prev.filter((n) => n !== data1))
          }
        }
      })
      setMidiDeviceName(names[0] || (lang === 'zh' ? '未检测到外接 MIDI 设备（可直接使用屏幕键盘）' : 'No hardware device (use on-screen keys)'))
      setMidiStatus('connected')
    } catch {
      setMidiStatus('denied')
    }
  }

  function triggerPianoKey(midi: number, vel = 0.72) {
    studioSynth.playNote(midi, sustainPedal ? 1.6 : 0.9, 'piano', vel)
    setActiveMidiNotes((prev) => [...new Set([...prev, midi])])
    const name = midiToNoteName(midi)
    rollSeqRef.current += 1
    setPianoRoll((prev) => [{ id: rollSeqRef.current, midi, name, ts: Date.now() }, ...prev.slice(0, 17)])
    setLatestEvidence({
      instrument: 'piano',
      target_note: name,
      mean_cents_error: 0,
      std_cents_error: 0,
      voiced_ratio: 1,
      vibrato_rate_hz: null,
      vibrato_extent_cents: null,
      source_label: `Piano Practice (${name})`,
      recorded_at: new Date().toISOString(),
    })
    window.setTimeout(() => {
      setActiveMidiNotes((prev) => prev.filter((n) => n !== midi))
    }, sustainPedal ? 900 : 380)
  }

  function playGuitarPhrase() {
    guitarNotes.forEach((m, idx) => {
      studioSynth.playNote(m, 0.55, 'guitar', 0.7, idx * 0.32)
      window.setTimeout(() => setActiveStepIdx(idx), idx * 320)
    })
  }

  function strumChord(chord: GuitarChordDiagram) {
    setSelectedChord(chord)
    chord.midis.forEach((m, i) => {
      studioSynth.playNote(m + capo, 1.35, 'guitar', 0.65, i * 0.045)
    })
  }

  const centsNeedlePct =
    liveCents !== null ? Math.max(2, Math.min(98, 50 + (liveCents / 50) * 48)) : 50
  const detectedChord = useMemo(() => recognizeChord(activeMidiNotes), [activeMidiNotes])

  // ---- Ctrl+K 命令面板: 本页真实动作(切乐器/节拍器/MIDI/试听) ----
  const commands: CommandItem[] = [
    { id: 'tab-violin', label: lang === 'zh' ? '切换到小提琴' : 'Switch to Violin', hint: 'TAB', run: () => setTab('violin') },
    { id: 'tab-piano', label: lang === 'zh' ? '切换到钢琴' : 'Switch to Piano', run: () => setTab('piano') },
    { id: 'tab-guitar', label: lang === 'zh' ? '切换到吉他' : 'Switch to Guitar', run: () => setTab('guitar') },
    { id: 'metro-toggle', label: metroOn ? (lang === 'zh' ? '停止节拍器' : 'Stop metronome') : lang === 'zh' ? '开启节拍器' : 'Start metronome', run: () => setMetroOn((v) => !v) },
    { id: 'midi-connect', label: lang === 'zh' ? '连接 Web MIDI' : 'Connect Web MIDI', run: () => void connectWebMidi() },
    { id: 'guitar-play', label: lang === 'zh' ? '试听吉他乐句' : 'Play guitar phrase', run: () => playGuitarPhrase() },
    { id: 'guitar-reset', label: lang === 'zh' ? '重置吉他音列' : 'Reset guitar notes', run: () => setGuitarNotes([52, 59, 64, 67, 71, 67, 64, 59]) },
    { id: 'clear-roll', label: lang === 'zh' ? '清空 Piano Roll' : 'Clear piano roll', run: () => setPianoRoll([]) },
  ]

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="vs-eyebrow mb-1 block">
            {lang === 'zh' ? '工作站 · WORKSTATION' : 'WORKSTATION'}
          </span>
          <h1 className="text-[17px] font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? '三乐器专业练琴室' : 'Multi-Instrument Practice Room'}
          </h1>
          <p className="mt-1 text-xs text-on-surface-variant">
            {lang === 'zh'
              ? '小提琴 YIN 音准/揉弦/长音录音 · 钢琴 Web MIDI/踏板/和弦识别 · 吉他多调弦/变调夹/和弦图与维特比指法'
              : 'Violin YIN tuner/vibrato/recording · Piano Web MIDI/sustain/chords · Guitar tunings/capo/chord diagrams & Viterbi DP'}
          </p>
        </div>
        <div className="flex rounded border border-outline-variant/50">
          {(
            [
              { id: 'violin', icon: 'graphic_eq', label: lang === 'zh' ? '小提琴' : 'Violin' },
              { id: 'piano', icon: 'piano', label: lang === 'zh' ? '钢琴' : 'Piano' },
              { id: 'guitar', icon: 'music_note', label: lang === 'zh' ? '吉他' : 'Guitar' },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={tab === item.id}
              onClick={() => setTab(item.id)}
              className={`vs-segment inline-flex items-center gap-1.5 ${tab === item.id ? 'vs-segment-active' : ''}`}
            >
              <Icon name={item.icon} className="text-[16px]" />
              <span>{item.label}</span>
            </button>
          ))}
        </div>
      </header>

      {/* ==================== VIOLIN TAB ==================== */}
      {tab === 'violin' && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="vs-panel lg:col-span-8">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh' ? '小提琴声学调音、揉弦与长音录制' : 'Violin Acoustic Tuner, Vibrato & Recording'}
              </span>
              <CapabilityTag status="tested" />
            </div>
            <div className="p-5">
              <p className="mb-4 text-xs text-silver-meta">
                {lang === 'zh'
                  ? '浏览器本地 Web Audio YIN 实时计算，录音自动保存为 WAV 并加入底部全局播放器'
                  : 'Local Web Audio YIN pitch tracker; recordings save as PCM WAV directly into the Global Player'}
              </p>

            {/* 四联读数: 一行等分四格共享 1px 缝; 数值全 mono tabular, 无数据写 — (Blackmagic) */}
            {/* Quad readout: four equal cells with 1px seams; mono tabular values */}
            <div className="vs-strip grid grid-cols-2 sm:grid-cols-4">
              <div className="p-4">
                <div className="vs-readout-label">
                  {lang === 'zh' ? '实时音高' : 'Detected'}
                </div>
                <div className="tabular-metrics mt-1 text-3xl font-semibold text-on-surface">
                  {liveHz ? liveNote : '—'}
                </div>
                <div className="tabular-metrics text-xs text-silver-meta">
                  {liveHz ? `${liveHz.toFixed(1)} Hz` : '— Hz'}
                </div>
              </div>

              <div className="p-4">
                <div className="vs-readout-label">
                  {lang === 'zh' ? '音分偏差' : 'Cents Error'}
                </div>
                <div
                  className={`tabular-metrics mt-1 text-3xl font-semibold ${
                    liveCents === null
                      ? 'text-silver-meta'
                      : Math.abs(liveCents) <= 18
                        ? 'text-primary'
                        : 'text-error'
                  }`}
                >
                  {liveCents !== null ? `${liveCents > 0 ? '+' : ''}${liveCents.toFixed(1)} c` : '—'}
                </div>
                <div className="text-[11px] text-silver-meta">A4 = {a4Hz} Hz</div>
              </div>

              <div className="p-4">
                <div className="vs-readout-label">
                  {lang === 'zh' ? '实时揉弦' : 'Live Vibrato'}
                </div>
                <div className="tabular-metrics mt-1 text-2xl font-semibold text-primary">
                  {liveVibRate ? `${liveVibRate} Hz` : '—'}
                </div>
                <div className="text-[11px] text-silver-meta">
                  {liveVibExtent ? `±${liveVibExtent} c` : lang === 'zh' ? '稳定音/待检测' : 'Steady / waiting'}
                </div>
              </div>

              <div className="p-4">
                <div className="vs-readout-label">
                  {lang === 'zh' ? '长音稳定度' : 'Long-Tone'}
                </div>
                <div className="tabular-metrics mt-1 text-2xl font-semibold text-primary">
                  {longToneScore !== null ? `${longToneScore}/100` : '—'}
                </div>
                <div className="text-[11px] text-silver-meta">
                  RMS {Math.round(Math.min(1, liveRms * 12) * 100)}%
                </div>
              </div>
            </div>

              {/* Cents Gauge: 井底 + teal 指针 + 阈值硬切(不渐进过渡色) */}
              {/* Cents gauge: well base + teal needle; color flips hard at threshold */}
              <div className="mt-5">
                <div className="vs-well relative h-3 overflow-hidden">
                  <div className="absolute left-[42%] top-0 h-full w-[16%] bg-primary/15" />
                  <div className="absolute left-1/2 top-0 h-full w-[2px] -translate-x-1/2 bg-primary-container" />
                  <div
                    aria-hidden="true"
                    className="absolute top-1/2 h-4 w-2 -translate-x-1/2 -translate-y-1/2 rounded transition-all duration-75"
                    style={{
                      left: `${centsNeedlePct}%`,
                      backgroundColor:
                        liveCents !== null && Math.abs(liveCents) > 18
                          ? 'var(--vs-danger)'
                          : 'var(--vs-teal)',
                    }}
                  />
                </div>
                <div className="tabular-metrics mt-1.5 flex justify-between text-[10px] text-silver-meta">
                  <span>-50c Flat</span>
                  <span>0c Center</span>
                  <span>+50c Sharp</span>
                </div>
              </div>
            </div>

            {micError && (
              <div className="mx-5 mb-5 rounded-lg border border-error/40 bg-error/10 px-4 py-2.5 text-xs text-error">
                {micError}
              </div>
            )}

            {/* Action Controls */}
            <div className="flex flex-wrap items-center gap-2.5 border-t border-outline-variant/40 px-5 py-4">
              {!micActive ? (
                <button type="button" onClick={startMic} className="btn-primary">
                  <Icon name="mic" className="text-[18px]" />
                  <span>{lang === 'zh' ? '开启实时麦克风' : 'Start Live Microphone'}</span>
                </button>
              ) : (
                <button type="button" onClick={stopMic} className="btn-secondary">
                  <Icon name="mic_off" className="text-[18px]" />
                  <span>{lang === 'zh' ? '停止监听' : 'Stop Mic'}</span>
                </button>
              )}

              {micActive && !recording && (
                <button type="button" onClick={startRecordingTake} className="btn-amber">
                  <Icon name="fiber_manual_record" className="text-[18px]" />
                  <span>{lang === 'zh' ? '录制并保存 WAV' : 'Record & Save WAV'}</span>
                </button>
              )}

              {recording && (
                <button
                  type="button"
                  onClick={stopAndAnalyzeTake}
                  className="btn-secondary border-error/60 bg-error/10 text-error"
                >
                  <span className="vs-status-dot vs-status-dot-danger" />
                  <Icon name="stop" className="text-[18px]" />
                  <span className="tabular-metrics">
                    {lang === 'zh' ? `停止并分析 (${recSec}s)` : `Stop & Analyze (${recSec}s)`}
                  </span>
                </button>
              )}

              <div className="ml-auto flex items-center gap-2 text-xs text-silver-meta">
                <span>A4:</span>
                {[440, 442, 415].map((hz) => (
                  <button
                    key={hz}
                    type="button"
                    onClick={() => setA4Hz(hz)}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                      a4Hz === hz
                        ? 'bg-primary-container text-on-primary-fixed'
                        : 'border border-outline-variant/60 text-silver-meta'
                    }`}
                  >
                    {hz}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Right Rail: Open-String Drones + Metronome + History */}
          <div className="space-y-2.5 lg:col-span-4">
            <div className="vs-panel">
              <div className="vs-panel-head">
                <span>{lang === 'zh' ? '空弦标准音持续监听' : 'Open-String Reference Drones'}</span>
              </div>
              <div className="grid grid-cols-2 gap-2 p-4">
                {VIOLIN_STRINGS.map((st) => (
                  <button
                    key={st.name}
                    type="button"
                    onClick={() => {
                      setTargetNote(st.name)
                      studioSynth.playNote(st.midi, 2.0, 'violin', 0.65)
                    }}
                    className={`rounded-lg border px-3 py-2.5 text-left transition-colors ${
                      targetNote === st.name
                        ? 'border-primary-container bg-primary-container/15 text-primary'
                        : 'border-outline-variant/50 bg-graphite-surface text-on-surface hover:border-primary-container/40'
                    }`}
                  >
                    <div className="text-sm font-semibold">{st.name}</div>
                    <div className="tabular-metrics text-[11px] text-silver-meta">{st.hz.toFixed(1)} Hz</div>
                  </button>
                ))}
              </div>
            </div>

            {/* Built-in Metronome: 金 = 当前拍/「正在发生」标记 */}
            {/* Metronome: champagne = current beat marker */}
            <div className="vs-panel">
              <div className="vs-panel-head">
                <span>{lang === 'zh' ? '节拍器' : 'Metronome'}</span>
                <span className="tabular-metrics text-sm font-semibold text-champagne-strong">{metroBpm} BPM</span>
              </div>
              <div className="p-4">
              <input
                type="range"
                min={44}
                max={176}
                aria-label={lang === 'zh' ? '节拍器速度' : 'Metronome tempo'}
                value={metroBpm}
                onChange={(e) => setMetroBpm(Number(e.target.value))}
                className="mt-1 w-full accent-amber-glow"
              />
              <div className="mt-3 flex items-center justify-between">
                <div className="flex gap-1.5">
                  {[1, 2, 3, 4].map((b) => (
                    <span
                      key={b}
                      className={`h-2.5 w-2.5 rounded-full transition-colors ${
                        metroOn && metroBeat === b
                          ? b === 1
                            ? 'bg-amber-glow'
                            : 'bg-primary-container'
                          : 'bg-outline-variant/50'
                      }`}
                    />
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => setMetroOn((v) => !v)}
                  className={metroOn ? 'btn-amber text-xs' : 'btn-secondary text-xs'}
                >
                  <Icon name={metroOn ? 'stop' : 'play_arrow'} className="text-[16px]" />
                  <span>{metroOn ? (lang === 'zh' ? '停止' : 'Stop') : lang === 'zh' ? '开启节拍器' : 'Start'}</span>
                </button>
              </div>
              </div>
            </div>

            {/* Real Local Practice History */}
            <div className="vs-panel">
              <div className="vs-panel-head">
                <span>{lang === 'zh' ? '历史练习对比' : 'Practice History'}</span>
              </div>
              <div className="p-4 text-xs">
              {practiceRecords.length === 0 ? (
                <p className="text-silver-meta">
                  {lang === 'zh'
                    ? '完成首次录音或上传音频后，此处将显示真实的历次偏差对比。'
                    : 'Your real recordings & uploads will appear here for session-to-session comparison.'}
                </p>
              ) : (
                <div className="space-y-1.5">
                  {practiceRecords.slice(0, 4).map((rec) => (
                    <button
                      key={rec.id}
                      type="button"
                      onClick={() => rec.analysisId && navigate(`/analysis/${rec.analysisId}`)}
                      className="vs-well flex w-full items-center justify-between px-3 py-2 text-left hover:border-primary-container/50"
                    >
                      <span className="truncate font-medium text-on-surface">{rec.title}</span>
                      <span className="tabular-metrics shrink-0 text-primary">
                        {rec.meanCentsError !== null
                          ? `${rec.meanCentsError > 0 ? '+' : ''}${rec.meanCentsError.toFixed(1)}c`
                          : '—'}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ==================== PIANO TAB ==================== */}
      {tab === 'piano' && (
        <div className="space-y-2.5">
          <div className="vs-panel">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh'
                  ? '钢琴 Web MIDI、延音踏板、Piano Roll 与和弦识别'
                  : 'Piano Web MIDI, Sustain Pedal, Piano Roll & Chord Recognition'}
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <button type="button" onClick={connectWebMidi} className="btn-primary px-3 py-1.5 text-xs">
                  <Icon name="usb" className="text-[16px]" />
                  <span>{lang === 'zh' ? '连接 Web MIDI' : 'Connect Web MIDI'}</span>
                </button>
                <button
                  type="button"
                  aria-pressed={sustainPedal}
                  onClick={() => setSustainPedal((s) => !s)}
                  className={sustainPedal ? 'btn-amber px-3 py-1.5 text-xs' : 'btn-secondary px-3 py-1.5 text-xs'}
                >
                  <span>
                    {lang === 'zh' ? '延音踏板 (CC64)' : 'Sustain (CC64)'}: {sustainPedal ? 'ON' : 'OFF'}
                  </span>
                </button>
              </div>
            </div>
            <div className="p-5">
              <p className="mb-3 text-xs text-silver-meta">
                {lang === 'zh'
                  ? '支持标准 USB/蓝牙 MIDI 键盘与左右手分声部训练；多声部音频转谱由自托管后端 Transkun/Basic Pitch 执行'
                  : 'Supports USB/BLE MIDI keyboards & L/R hand split drills; polyphonic audio AMT uses self-hosted Transkun/Basic Pitch'}
              </p>

            {midiStatus !== 'idle' && (
              <div className="vs-well mb-3 px-3.5 py-2 text-xs text-on-surface-variant">
                {midiStatus === 'connected' && `${lang === 'zh' ? 'MIDI 状态' : 'MIDI Status'}: ${midiDeviceName}`}
                {midiStatus === 'unsupported' &&
                  (lang === 'zh'
                    ? '当前浏览器不支持 Web MIDI API，可直接使用下方 25 键互动键盘。'
                    : 'Web MIDI API is not supported in this browser; use the interactive 25-key keyboard below.')}
                {midiStatus === 'denied' &&
                  (lang === 'zh' ? 'MIDI 权限被拒绝。' : 'MIDI permission denied.')}
              </div>
            )}

            {/* Status Strip: Hand Split + Detected Chord */}
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-1.5 text-xs">
                <span className="text-silver-meta">{lang === 'zh' ? '分手训练：' : 'Hand Split:'}</span>
                {(['both', 'left', 'right'] as const).map((h) => (
                  <button
                    key={h}
                    type="button"
                    onClick={() => setHandDrill(h)}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                      handDrill === h
                        ? 'bg-primary-container text-on-primary-fixed'
                        : 'border border-outline-variant/60 text-silver-meta'
                    }`}
                  >
                    {h === 'both'
                      ? lang === 'zh'
                        ? '双手 (C4–C6)'
                        : 'Both'
                      : h === 'left'
                        ? lang === 'zh'
                          ? '左手区 (C4–B4)'
                          : 'Left (C4–B4)'
                        : lang === 'zh'
                          ? '右手区 (C5–C6)'
                          : 'Right (C5–C6)'}
                  </button>
                ))}
              </div>
              <div className="studio-inset flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs">
                <span className="text-silver-meta">{lang === 'zh' ? '识别和弦：' : 'Detected Chord:'}</span>
                <span className="font-semibold text-amber-glow">{detectedChord}</span>
              </div>
            </div>

            {/* Interactive 2-Octave Keyboard — 键皮用语义 token, 双主题不破(禁 bg-white 硬编码) */}
            {/* Keyboard: semantic tokens only, no raw bg-white */}
            <div className="vs-well mt-4 overflow-x-auto p-4">
              <div className="flex min-w-[660px] gap-1">
                {PIANO_KEYS.map((k) => {
                  const active = activeMidiNotes.includes(k.midi)
                  const dimmed =
                    (handDrill === 'left' && k.midi >= 72) || (handDrill === 'right' && k.midi < 72)
                  return (
                    <button
                      key={k.midi}
                      type="button"
                      aria-label={lang === 'zh' ? `弹奏 ${k.name}` : `Play ${k.name}`}
                      onClick={() => triggerPianoKey(k.midi)}
                      className={`flex flex-1 flex-col items-center justify-end rounded-b-md border pb-2 text-[10px] font-medium transition-all ${
                        dimmed ? 'opacity-35' : ''
                      } ${
                        k.isBlack
                          ? active
                            ? 'h-24 border-primary-container bg-primary-container text-on-primary-fixed'
                            : 'h-24 border-outline-variant bg-graphite-deep text-silver-meta hover:bg-graphite-elevated'
                          : active
                            ? 'h-36 border-primary-container bg-primary-container/25 text-primary'
                            : 'h-36 border-outline-variant/70 bg-surface-bright text-on-surface hover:bg-surface-container-high'
                      }`}
                    >
                      <span>{k.name}</span>
                    </button>
                  )
                })}
              </div>
            </div>

            {/* Live Piano Roll Strip */}
            <div className="mt-4">
              <div className="mb-1.5 flex items-center justify-between text-xs text-silver-meta">
                <span>{lang === 'zh' ? '实时 Piano Roll 音符流' : 'Live Piano Roll Stream'}</span>
                <button
                  type="button"
                  onClick={() => setPianoRoll([])}
                  className="text-[11px] text-primary hover:underline"
                >
                  {lang === 'zh' ? '清空' : 'Clear'}
                </button>
              </div>
              <div className="vs-well flex min-h-[54px] flex-wrap items-center gap-1.5 p-3">
                {pianoRoll.length === 0 ? (
                  <span className="text-xs text-silver-meta" data-testid="practice-roll-empty">
                    {lang === 'zh' ? '弹奏键盘或连接 MIDI 即可记录音符事件…' : 'Play keys or connect MIDI to record note events…'}
                  </span>
                ) : (
                  pianoRoll.map((ev) => (
                    <span
                      key={ev.id}
                      className={`rounded px-2 py-1 font-data-mono text-xs font-medium ${
                        ev.midi < 72
                          ? 'bg-champagne/15 text-champagne-strong'
                          : 'bg-primary-container/20 text-primary'
                      }`}
                    >
                      {ev.name}
                    </span>
                  ))
                )}
              </div>
            </div>
            </div>
          </div>
        </div>
      )}

      {/* ==================== GUITAR TAB ==================== */}
      {tab === 'guitar' && (
        <div className="space-y-2.5">
          <div className="vs-panel">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh'
                  ? '吉他指板、多调弦、变调夹与维特比 DP 指法优化'
                  : 'Guitar Fretboard, Alternate Tunings, Capo & Viterbi DP'}
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  aria-pressed={guitarAlgo === 'viterbi'}
                  onClick={() => setGuitarAlgo('viterbi')}
                  className={`vs-segment ${guitarAlgo === 'viterbi' ? 'vs-segment-active' : 'border border-outline-variant/60'}`}
                >
                  <span className="tabular-metrics">Viterbi DP ({dpResult.total_hand_shift})</span>
                </button>
                <button
                  type="button"
                  aria-pressed={guitarAlgo === 'greedy'}
                  onClick={() => setGuitarAlgo('greedy')}
                  className={`vs-segment ${
                    guitarAlgo === 'greedy'
                      ? 'bg-champagne/15 text-champagne-strong shadow-[inset_0_2px_0_0_var(--vs-champagne)]'
                      : 'border border-outline-variant/60'
                  }`}
                >
                  <span className="tabular-metrics">Greedy ({greedyResult.total_hand_shift})</span>
                </button>
                <button type="button" onClick={playGuitarPhrase} className="btn-secondary px-3 py-1.5 text-xs">
                  <Icon name="play_arrow" className="text-[16px]" />
                  <span>{lang === 'zh' ? '试听乐句' : 'Play Phrase'}</span>
                </button>
              </div>
            </div>
            <div className="p-5">
              <p className="mb-4 text-xs text-silver-meta">
                {lang === 'zh'
                  ? '真实计算换把总距离、可演奏性评分并检测超音域不可达音符'
                  : 'Computes physical hand shift, playability score, and flags unreachable notes under current tuning/capo'}
              </p>

            {/* Tuning & Capo Controls */}
            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="studio-inset rounded-lg p-3">
                <label className="text-[11px] font-medium text-silver-meta">
                  {lang === 'zh' ? '调弦预设' : 'Tuning'}
                </label>
                <select
                  value={tuningKey}
                  onChange={(e) => setTuningKey(e.target.value)}
                  className="studio-input mt-1.5 w-full rounded-md px-2.5 py-1.5 text-xs"
                >
                  {Object.entries(GUITAR_TUNINGS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="studio-inset rounded-lg p-3">
                <div className="flex items-center justify-between text-[11px] font-medium text-silver-meta">
                  <span>{lang === 'zh' ? '变调夹 (Capo)' : 'Capo Fret'}</span>
                  <span className="tabular-metrics font-semibold text-amber-glow">
                    {capo === 0 ? 'None' : `Fret ${capo}`}
                  </span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={7}
                  value={capo}
                  onChange={(e) => setCapo(Number(e.target.value))}
                  className="mt-2.5 w-full accent-amber-glow"
                />
              </div>

              <div className="studio-inset flex flex-col justify-center rounded-lg p-3">
                <div className="text-[11px] text-silver-meta">
                  {lang === 'zh' ? '可演奏性评估' : 'Playability Score'}
                </div>
                <div className="tabular-metrics mt-0.5 flex items-baseline gap-2">
                  <span className="text-xl font-bold text-primary">{shownGuitar.playability_score}/100</span>
                  <span className="text-[11px] text-silver-meta">Cost {shownGuitar.total_cost}</span>
                </div>
              </div>
            </div>

            {shownGuitar.infeasible_indices.length > 0 && (
              <div className="mt-3 rounded-lg border border-error/40 bg-error/10 px-3.5 py-2 text-xs text-error">
                {lang === 'zh'
                  ? `警告：当前调弦与变调夹 (Capo ${capo}) 下，有 ${shownGuitar.infeasible_indices.length} 个音符超出指板音域（索引：${shownGuitar.infeasible_indices.map((i) => i + 1).join(', ')}）。请降低变调夹或切换调弦。`
                  : `Infeasible fingering alert: ${shownGuitar.infeasible_indices.length} note(s) unreachable under current tuning/Capo ${capo} (steps: ${shownGuitar.infeasible_indices.map((i) => i + 1).join(', ')}).`}
              </div>
            )}

            {/* Note Sequence Strip */}
            <div className="mt-4 flex flex-wrap gap-1.5">
              {guitarNotes.map((m, idx) => {
                const pos = shownGuitar.positions[idx]
                const infeasible = pos?.playable === false
                return (
                  <button
                    key={`${idx}-${m}`}
                    type="button"
                    onClick={() => {
                      setActiveStepIdx(idx)
                      studioSynth.playNote(m, 0.7, 'guitar', 0.72)
                    }}
                    className={`rounded-lg border px-2.5 py-1.5 text-left text-xs transition-colors ${
                      infeasible
                        ? 'border-error-red bg-error-red/15 text-error'
                        : activeStepIdx === idx
                          ? 'border-primary-container bg-primary-container/15 text-primary'
                          : 'border-outline-variant/50 bg-graphite-surface text-on-surface'
                    }`}
                  >
                    <div className="font-semibold">{midiToNoteName(m)}</div>
                    <div className="tabular-metrics text-[10px] text-silver-meta">
                      {infeasible ? 'N/A' : `S${pos.string} · F${pos.fret}`}
                    </div>
                  </button>
                )
              })}
              <button
                type="button"
                onClick={() => setGuitarNotes([52, 59, 64, 67, 71, 67, 64, 59])}
                className="rounded-lg border border-outline-variant/50 px-2.5 py-1.5 text-xs text-silver-meta hover:text-on-surface"
              >
                {lang === 'zh' ? '重置音列' : 'Reset'}
              </button>
            </div>

            {/* Interactive 6-String x 13-Fret Fretboard */}
            <div className="vs-well mt-4 overflow-x-auto p-4">
              <div className="min-w-[660px] space-y-1.5">
                {currentTuningMidis.map((openMidi, sIdx) => {
                  const stringNum = sIdx + 1
                  const activePos = shownGuitar.positions[activeStepIdx]
                  return (
                    <div key={stringNum} className="grid grid-cols-[repeat(14,minmax(0,1fr))] items-center gap-1">
                      <span className="tabular-metrics text-[11px] font-semibold text-silver-meta">
                        S{stringNum} ({midiToNoteName(openMidi + capo)})
                      </span>
                      {Array.from({ length: 13 }, (_, fret) => {
                        const midi = openMidi + capo + fret
                        const isTarget =
                          activePos?.playable !== false &&
                          activePos?.string === stringNum &&
                          activePos?.fret === fret
                        return (
                          <button
                            key={fret}
                            type="button"
                            onClick={() => {
                              studioSynth.playNote(midi, 0.7, 'guitar', 0.7)
                              setGuitarNotes((prev) => [...prev.slice(-11), midi])
                              setActiveStepIdx(Math.min(11, guitarNotes.length))
                            }}
                            className={`h-7 rounded border text-[10px] font-medium transition-colors ${
                              isTarget
                                ? 'border-primary-container bg-primary-container font-bold text-on-primary-fixed'
                                : 'border-outline-variant/40 bg-graphite-surface text-silver-meta hover:border-amber-glow/60 hover:text-on-surface'
                            }`}
                          >
                            {isTarget ? `F${fret}` : fret}
                          </button>
                        )
                      })}
                    </div>
                  )
                })}
              </div>
            </div>
            </div>
          </div>

          {/* Guitar Chord Diagrams & Switching Trainer */}
          <div className="vs-panel">
            <div className="vs-panel-head">
              <span>
                {lang === 'zh' ? '常用和弦指法图与扫弦切换练习' : 'Chord Diagrams & Strum Practice'}
              </span>
              <span className="text-xs font-medium normal-case tracking-normal text-champagne-strong">
                {lang === 'zh' ? '当前选中：' : 'Active:'} {selectedChord.name}
              </span>
            </div>
            <div className="p-5">
              <p className="mb-4 text-xs text-silver-meta">
                {lang === 'zh'
                  ? '点击任意和弦即可试听当前变调夹下的分解扫弦并查看按弦指法'
                  : 'Click any chord card to audition strummed voicing (with active Capo) and inspect fingering'}
              </p>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                {GUITAR_CHORDS.map((ch) => {
                  const active = selectedChord.name === ch.name
                  return (
                    <button
                      key={ch.name}
                      type="button"
                      onClick={() => strumChord(ch)}
                      className={`flex flex-col items-center rounded-xl border p-3 transition-colors ${
                        active
                          ? 'border-champagne bg-champagne/10 text-on-surface'
                          : 'border-outline-variant/50 bg-graphite-surface text-on-surface-variant hover:border-primary-container/50'
                      }`}
                    >
                      <span className="text-xs font-semibold text-on-surface">{ch.name}</span>
                      <ChordDiagramSvg chord={ch} />
                    </button>
                  )
                })}
              </div>
            </div>
          </div>
        </div>
      )}

      <CommandPalette commands={commands} kbdHint="Ctrl K" />
    </div>
  )
}
