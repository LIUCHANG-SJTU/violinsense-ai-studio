import { midiToHz } from './audioEngine'

/** Encode a real 16-bit PCM RIFF/WAVE Blob from a Web Audio AudioBuffer. */
export function encodeWavBlob(buffer: AudioBuffer): Blob {
  const numChannels = Math.min(2, buffer.numberOfChannels)
  const sampleRate = buffer.sampleRate
  const length = buffer.length
  const bytesPerSample = 2
  const blockAlign = numChannels * bytesPerSample
  const dataSize = length * blockAlign
  const out = new ArrayBuffer(44 + dataSize)
  const view = new DataView(out)

  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i))
  }

  writeStr(0, 'RIFF')
  view.setUint32(4, 36 + dataSize, true)
  writeStr(8, 'WAVE')
  writeStr(12, 'fmt ')
  view.setUint32(16, 16, true) // PCM chunk size
  view.setUint16(20, 1, true) // PCM format
  view.setUint16(22, numChannels, true)
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * blockAlign, true)
  view.setUint16(32, blockAlign, true)
  view.setUint16(34, 16, true) // 16-bit
  writeStr(36, 'data')
  view.setUint32(40, dataSize, true)

  const channels: Float32Array[] = []
  for (let c = 0; c < numChannels; c++) channels.push(buffer.getChannelData(c))

  let offset = 44
  for (let i = 0; i < length; i++) {
    for (let c = 0; c < numChannels; c++) {
      const sample = Math.max(-1, Math.min(1, channels[c][i]))
      view.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true)
      offset += 2
    }
  }

  return new Blob([out], { type: 'audio/wav' })
}

/** Extract real amplitude peaks (10..100) directly from an AudioBuffer. */
export function extractWaveformPeaks(buffer: AudioBuffer, barCount = 64): number[] {
  const ch = buffer.getChannelData(0)
  const step = Math.max(1, Math.floor(ch.length / barCount))
  const peaks: number[] = []
  let globalMax = 0.001
  const raw: number[] = []
  for (let i = 0; i < barCount; i++) {
    const start = i * step
    const end = Math.min(ch.length, start + step)
    let peak = 0
    for (let j = start; j < end; j++) {
      const v = Math.abs(ch[j])
      if (v > peak) peak = v
    }
    raw.push(peak)
    if (peak > globalMax) globalMax = peak
  }
  for (const p of raw) {
    peaks.push(Math.max(8, Math.round((p / globalMax) * 100)))
  }
  return peaks
}

/** Decode any browser-supported audio Blob into an AudioBuffer. */
export async function decodeBlobToAudioBuffer(blob: Blob): Promise<AudioBuffer> {
  const arr = await blob.arrayBuffer()
  const AC =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
  const ctx = new AC()
  try {
    return await ctx.decodeAudioData(arr.slice(0))
  } finally {
    void ctx.close()
  }
}

/** DSP 1: Peak normalization to -1 dBFS (linear peak = 0.891). */
export function normalizeAudioBuffer(buffer: AudioBuffer, targetPeak = 0.891): AudioBuffer {
  const AC =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
  const ctx = new AC()
  const out = ctx.createBuffer(buffer.numberOfChannels, buffer.length, buffer.sampleRate)
  let peak = 0
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const data = buffer.getChannelData(c)
    for (let i = 0; i < data.length; i++) {
      const v = Math.abs(data[i])
      if (v > peak) peak = v
    }
  }
  const gain = peak > 1e-5 ? targetPeak / peak : 1
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const src = buffer.getChannelData(c)
    const dst = out.getChannelData(c)
    for (let i = 0; i < src.length; i++) dst[i] = Math.max(-1, Math.min(1, src[i] * gain))
  }
  void ctx.close()
  return out
}

/** DSP 2: Basic 90 Hz high-pass filter + gentle noise gate for rumble & room hiss reduction. */
export function denoiseAudioBuffer(buffer: AudioBuffer, gateThreshold = 0.012): AudioBuffer {
  const AC =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
  const ctx = new AC()
  const out = ctx.createBuffer(buffer.numberOfChannels, buffer.length, buffer.sampleRate)
  const rc = 1 / (2 * Math.PI * 90)
  const dt = 1 / buffer.sampleRate
  const alpha = rc / (rc + dt)

  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const src = buffer.getChannelData(c)
    const dst = out.getChannelData(c)
    let prevY = 0
    let prevX = 0
    for (let i = 0; i < src.length; i++) {
      const y = alpha * (prevY + src[i] - prevX)
      prevX = src[i]
      prevY = y
      // Soft knee attenuation below gateThreshold
      const absY = Math.abs(y)
      const scale = absY < gateThreshold ? (absY / gateThreshold) ** 2 : 1
      dst[i] = y * scale
    }
  }
  void ctx.close()
  return out
}

/** DSP 3: Trim AudioBuffer cleanly between startSec and endSec. */
export function trimAudioBuffer(
  buffer: AudioBuffer,
  startSec: number,
  endSec: number,
): AudioBuffer {
  const sr = buffer.sampleRate
  const s0 = Math.max(0, Math.min(buffer.length - 1, Math.floor(startSec * sr)))
  const s1 = Math.max(s0 + Math.floor(sr * 0.2), Math.min(buffer.length, Math.floor(endSec * sr)))
  const newLen = Math.max(1, s1 - s0)
  const AC =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
  const ctx = new AC()
  const out = ctx.createBuffer(buffer.numberOfChannels, newLen, sr)
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    out.getChannelData(c).set(buffer.getChannelData(c).subarray(s0, s1))
  }
  void ctx.close()
  return out
}

/**
 * Render a real deterministic procedural chamber/piano backing WAV offline using
 * OfflineAudioContext. Always transparently labeled "Browser Procedural Synth" —
 * never disguised as ACE-Step neural audio.
 */
export async function renderProceduralBackingWav(params: {
  bpm: number
  musicKey: string
  durationSec: number
  sections: string[]
  seed: number
}): Promise<{ blob: Blob; waveform: number[]; durationSec: number }> {
  const sampleRate = 22050
  const dur = Math.max(6, Math.min(45, params.durationSec))
  const off = new OfflineAudioContext(2, Math.floor(sampleRate * dur), sampleRate)

  const roots: Record<string, number> = {
    'A major': 57,
    'D major': 62,
    'G major': 55,
    'C major': 60,
    'E minor': 52,
    'F major': 53,
  }
  const root = roots[params.musicKey] ?? 57
  const minor = params.musicKey.toLowerCase().includes('minor')
  const prog = minor ? [0, 3, 5, 7] : [0, 5, 7, 9]
  const beatSec = 60 / Math.max(48, Math.min(180, params.bpm))
  const totalBeats = Math.floor(dur / beatSec)

  // Deterministic pseudo-random helper from seed
  let s = (params.seed || 42) >>> 0
  const nextRand = () => {
    s = (s * 1664525 + 1013904223) >>> 0
    return s / 0xffffffff
  }

  for (let beat = 0; beat < totalBeats; beat++) {
    const t = beat * beatSec
    const bar = Math.floor(beat / 4)
    const chordRoot = root + prog[bar % prog.length]
    const third = minor && bar % prog.length === 0 ? 3 : 4
    const chord = [chordRoot - 12, chordRoot, chordRoot + third, chordRoot + 7]

    // Warm piano chord on downbeats
    if (beat % 4 === 0) {
      for (const m of chord) {
        const osc = off.createOscillator()
        const filter = off.createBiquadFilter()
        const gain = off.createGain()
        osc.type = 'triangle'
        osc.frequency.setValueAtTime(midiToHz(m), t)
        filter.type = 'lowpass'
        filter.frequency.setValueAtTime(2200, t)
        gain.gain.setValueAtTime(0.0001, t)
        gain.gain.linearRampToValueAtTime(0.11, t + 0.025)
        gain.gain.exponentialRampToValueAtTime(0.0001, Math.min(dur, t + beatSec * 3.8))
        osc.connect(filter)
        filter.connect(gain)
        gain.connect(off.destination)
        osc.start(t)
        osc.stop(Math.min(dur, t + beatSec * 3.9))
      }
    }

    // Arpeggiated acoustic upper voice on every beat
    const arpMidi = chord[1 + (beat % 3)] + (nextRand() > 0.68 ? 12 : 0)
    const osc = off.createOscillator()
    const g = off.createGain()
    osc.type = 'sine'
    osc.frequency.setValueAtTime(midiToHz(arpMidi), t)
    g.gain.setValueAtTime(0.0001, t)
    g.gain.linearRampToValueAtTime(0.085, t + 0.015)
    g.gain.exponentialRampToValueAtTime(0.0001, Math.min(dur, t + beatSec * 0.92))
    osc.connect(g)
    g.connect(off.destination)
    osc.start(t)
    osc.stop(Math.min(dur, t + beatSec * 0.95))
  }

  const rendered = await off.startRendering()
  return {
    blob: encodeWavBlob(rendered),
    waveform: extractWaveformPeaks(rendered, 64),
    durationSec: Number(rendered.duration.toFixed(2)),
  }
}

/** Real lyrics exporters: TXT, LRC (synced timestamps), and SRT subtitle format. */
export function buildLyricsLrc(title: string, lyrics: string, durationSec: number): string {
  const lines = lyrics.split('\n').map((l) => l.trim()).filter(Boolean)
  const step = Math.max(2, durationSec / Math.max(1, lines.length))
  const header = `[ti:${title}]\n[by:ViolinSense AI Studio]\n`
  const body = lines
    .map((line, i) => {
      const t = i * step
      const mm = String(Math.floor(t / 60)).padStart(2, '0')
      const ss = (t % 60).toFixed(2).padStart(5, '0')
      return `[${mm}:${ss}] ${line}`
    })
    .join('\n')
  return `${header}${body}\n`
}

export function buildLyricsSrt(lyrics: string, durationSec: number): string {
  const lines = lyrics.split('\n').map((l) => l.trim()).filter(Boolean)
  const step = Math.max(2, durationSec / Math.max(1, lines.length))
  const fmt = (sec: number) => {
    const h = String(Math.floor(sec / 3600)).padStart(2, '0')
    const m = String(Math.floor((sec % 3600) / 60)).padStart(2, '0')
    const s = String(Math.floor(sec % 60)).padStart(2, '0')
    const ms = String(Math.round((sec % 1) * 1000)).padStart(3, '0')
    return `${h}:${m}:${s},${ms}`
  }
  return lines
    .map((line, i) => `${i + 1}\n${fmt(i * step)} --> ${fmt((i + 1) * step - 0.1)}\n${line}\n`)
    .join('\n')
}

/** Detect supported browser video codecs honestly. */
export function getSupportedVideoMime(): string | null {
  if (typeof window === 'undefined' || typeof MediaRecorder === 'undefined') return null
  const candidates = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']
  for (const c of candidates) {
    if (MediaRecorder.isTypeSupported(c)) return c
  }
  return null
}

/** Render a real short WebM spectrum + lyrics visualizer video via HTML5 Canvas + MediaRecorder. */
export async function exportVisualizerVideo(params: {
  title: string
  subtitle: string
  waveform: number[]
  lyrics: string
  durationMs?: number
}): Promise<{ blob: Blob; mimeType: string }> {
  const mime = getSupportedVideoMime()
  if (!mime) {
    throw new Error('This browser does not support WebM MediaRecorder video capture.')
  }
  const canvas = document.createElement('canvas')
  canvas.width = 960
  canvas.height = 540
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('Canvas 2D context unavailable.')

  const stream = canvas.captureStream(24)
  const rec = new MediaRecorder(stream, { mimeType: mime })
  const chunks: Blob[] = []
  rec.ondataavailable = (e) => {
    if (e.data.size > 0) chunks.push(e.data)
  }

  const durMs = params.durationMs ?? 3200
  const lyricsLines = params.lyrics.split('\n').filter((l) => l.trim()).slice(0, 4)

  return new Promise((resolve, reject) => {
    rec.onerror = () => reject(new Error('MediaRecorder encoding failed.'))
    rec.onstop = () => resolve({ blob: new Blob(chunks, { type: mime }), mimeType: mime })
    rec.start()

    const start = performance.now()
    const drawFrame = () => {
      const elapsed = performance.now() - start
      const progress = Math.min(1, elapsed / durMs)

      ctx.fillStyle = '#111214'
      ctx.fillRect(0, 0, canvas.width, canvas.height)

      // Header text
      ctx.fillStyle = '#edeae4'
      ctx.font = '600 32px Georgia, serif'
      ctx.fillText(params.title, 56, 92)
      ctx.fillStyle = '#b5b8be'
      ctx.font = '500 16px monospace'
      ctx.fillText(params.subtitle, 56, 126)

      // Animated waveform bars
      const bars = params.waveform.length ? params.waveform : new Array(48).fill(40)
      const barW = (canvas.width - 112) / bars.length
      bars.forEach((h, i) => {
        const pulse = 0.72 + 0.28 * Math.sin(progress * Math.PI * 6 + i * 0.45)
        const pxH = Math.max(8, (h / 100) * 180 * pulse)
        ctx.fillStyle = i / bars.length <= progress ? '#49bfb3' : '#353840'
        ctx.fillRect(56 + i * barW, 340 - pxH, Math.max(3, barW - 4), pxH)
      })

      // Lyrics preview
      ctx.fillStyle = '#c98648'
      ctx.font = '500 18px sans-serif'
      const activeLine = lyricsLines[Math.floor(progress * lyricsLines.length) % Math.max(1, lyricsLines.length)] || ''
      ctx.fillText(activeLine.slice(0, 72), 56, 430)

      ctx.fillStyle = '#8b9099'
      ctx.font = '400 13px monospace'
      ctx.fillText('ViolinSense AI Studio · Local Visualizer Export', 56, 496)

      if (elapsed < durMs) {
        requestAnimationFrame(drawFrame)
      } else {
        rec.stop()
      }
    }
    requestAnimationFrame(drawFrame)
  })
}
