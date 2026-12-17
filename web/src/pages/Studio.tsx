import { useMemo, useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { CommandPalette, type CommandItem } from '../components/shell/CommandPalette'
import { ResizableSplit } from '../components/shell/ResizableSplit'
import { TransportBar } from '../components/shell/TransportBar'
import { useHotkeys } from '../components/shell/useHotkeys'
import { WaveformCanvas } from '../components/shell/WaveformCanvas'
import { submitGenerationJob } from '../data/api'
import { useI18n } from '../i18n'
import {
  buildLyricsLrc,
  buildLyricsSrt,
  decodeBlobToAudioBuffer,
  denoiseAudioBuffer,
  encodeWavBlob,
  exportVisualizerVideo,
  extractWaveformPeaks,
  getSupportedVideoMime,
  normalizeAudioBuffer,
  renderProceduralBackingWav,
  trimAudioBuffer,
} from '../lib/audioExport'
import type { LibraryTrack } from '../lib/mediaLibrary'
import { triggerFileDownload } from '../lib/musicir'
import { useStudio } from '../lib/studioStore'

/**
 * Studio — V1.0 设计语言 Phase III 换装(DESIGN.md §5 工作站语域)。
 * Studio — V1.0 Phase III workstation restyle.
 *
 * 范围 (Scope): 纯视觉重构 + 壳层交互增强 — vs-panel 面板丝印、ResizableSplit
 *   可调三栏、TransportBar(接全局播放器真实 currentTime/duration)、
 *   WaveformCanvas(真实 extractWaveformPeaks 峰值 + 播放头)、Ctrl+K 命令面板、
 *   空格播放快捷键(打字目标不劫持)。业务逻辑/数据接线/API 调用零改动。
 * Scope: visual rewrite + shell interaction wiring only — panels, resizable
 *   split, transport bar (real global-player clock), waveform canvas (real
 *   peaks), Ctrl+K palette, space-to-play hotkey. All logic/data/API unchanged.
 * 规范: web/design/DESIGN.md §3.2(等宽数字)/§4.3(缝与井)/§5(vs-panel)。
 * Spec: web/design/DESIGN.md.
 */

const STRUCTURE_BLOCKS = ['Intro', 'Verse', 'Chorus', 'Bridge', 'Solo', 'Outro']
const STYLES = [
  'Chamber Classical',
  'Baroque Strings',
  'Acoustic Folk',
  'Cinematic Piano & Violin',
  'Jazz Ballad',
  'Lo-Fi Study',
]
const MOODS = ['Warm & Lyrical', 'Focused & Precise', 'Dramatic', 'Serene', 'Energetic']
const KEYS = ['A Major', 'C Major', 'D Major', 'G Major', 'E Minor', 'A Minor']

export function Studio() {
  const { lang } = useI18n()
  const {
    apiBaseUrl,
    backendHealth,
    backendModels,
    jobs,
    addJob,
    tracks,
    saveTrackToLibrary,
    deleteTrackFromLibrary,
    toggleTrackFavorite,
    playTrack,
    currentTrack,
    isPlaying,
    currentTime,
    duration,
    togglePlay,
    seekTo,
  } = useStudio()

  // Left Column: Composition Controls
  const [title, setTitle] = useState('Autumn Chamber Etude')
  const [prompt, setPrompt] = useState(
    'Expressive chamber violin melody with warm piano accompaniment, steady rubato phrasing, natural hall ambience',
  )
  const [style, setStyle] = useState(STYLES[0])
  const [mood, setMood] = useState(MOODS[0])
  const [keySig, setKeySig] = useState(KEYS[0])
  const [bpm, setBpm] = useState(96)
  const [durationSec, setDurationSec] = useState(12)
  const [seed, setSeed] = useState(42)
  const [instrumental, setInstrumental] = useState(true)
  const [lyrics, setLyrics] = useState(
    '[Intro]\nSoft strings breathe across the quiet hall\n[Verse]\nAmber light settles on the cedar wood\n[Chorus]\nEvery phrase returns to resonant stillness',
  )
  const [structure, setStructure] = useState<string[]>(['Intro', 'Verse', 'Chorus', 'Outro'])

  // Center Column: Library & Generation
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<'all' | 'favorites' | 'synth' | 'practice' | 'upload'>('all')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [busyMsg, setBusyMsg] = useState('')
  const [statusNotice, setStatusNotice] = useState('')

  // Right Column: DSP Trim Controls
  const [trimStart, setTrimStart] = useState(0)
  const [trimEnd, setTrimEnd] = useState(8)
  const [exportingVideo, setExportingVideo] = useState(false)

  const selectedTrack: LibraryTrack | null = useMemo(() => {
    if (selectedId) {
      const found = tracks.find((t) => t.id === selectedId)
      if (found) return found
    }
    return currentTrack ?? tracks[0] ?? null
  }, [selectedId, tracks, currentTrack])

  const filteredTracks = useMemo(() => {
    return tracks.filter((t) => {
      if (filter === 'favorites' && !t.favorite) return false
      if (filter === 'synth' && t.sourceType !== 'browser_procedural') return false
      if (filter === 'practice' && t.sourceType !== 'recorded_take') return false
      if (filter === 'upload' && t.sourceType !== 'user_upload') return false
      if (search.trim()) {
        const q = search.trim().toLowerCase()
        return (
          t.title.toLowerCase().includes(q) ||
          t.folder.toLowerCase().includes(q) ||
          t.tags.some((tg) => tg.toLowerCase().includes(q))
        )
      }
      return true
    })
  }, [tracks, filter, search])

  const aceStepReady = Boolean(
    backendModels?.providers?.some(
      (p: { id: string; status: string }) => p.id.includes('ace') && p.status === 'ready',
    ),
  )
  const videoMime = useMemo(() => getSupportedVideoMime(), [])

  function toggleStructureBlock(block: string) {
    setStructure((prev) =>
      prev.includes(block)
        ? prev.length > 1
          ? prev.filter((b) => b !== block)
          : prev
        : [...prev, block],
    )
  }

  async function handleRenderBrowserSynth() {
    setBusyMsg(lang === 'zh' ? '正在浏览器本地渲染 16-bit PCM WAV 伴奏…' : 'Rendering 16-bit PCM WAV locally…')
    setStatusNotice('')
    try {
      const { blob, waveform, durationSec: realDur } = await renderProceduralBackingWav({
        bpm,
        musicKey: keySig,
        durationSec,
        sections: structure,
        seed,
      })
      const newTrack: LibraryTrack = {
        id: `synth_${Date.now().toString(36)}`,
        title: title.trim() || `${style} (${keySig})`,
        artist: 'Browser Procedural Synth (Local DSP)',
        sourceType: 'browser_procedural',
        bpm,
        musicKey: keySig,
        durationSec: realDur,
        lyrics: instrumental ? '' : lyrics,
        tags: [style, mood, keySig, 'browser-synth', ...structure],
        folder: style,
        favorite: false,
        waveform,
        mimeType: 'audio/wav',
        audioBlob: blob,
        createdAt: new Date().toISOString(),
      }
      await saveTrackToLibrary(newTrack)
      setSelectedId(newTrack.id)
      setTrimStart(0)
      setTrimEnd(Number(realDur.toFixed(1)))
      playTrack(newTrack)
      setStatusNotice(
        lang === 'zh'
          ? '已生成真实可下载的浏览器程序化 WAV 伴奏并存入本地曲库（非 ACE-Step GPU 神经网络输出）。'
          : 'Rendered real playable Browser Procedural WAV track and saved to IndexedDB (explicitly NOT ACE-Step GPU output).',
      )
    } catch {
      setStatusNotice(
        lang === 'zh' ? '浏览器离线音频渲染失败。' : 'Browser offline WAV rendering failed.',
      )
    } finally {
      setBusyMsg('')
    }
  }

  async function handleSubmitGpuJob() {
    setBusyMsg(lang === 'zh' ? '正在提交 ACE-Step 1.5 自托管任务…' : 'Submitting ACE-Step 1.5 self-hosted job…')
    setStatusNotice('')
    try {
      if (!backendHealth || !apiBaseUrl) {
        setStatusNotice(
          lang === 'zh'
            ? '当前处于浏览器本地模式，未连接自托管 FastAPI + ACE-Step GPU 后端。请先使用上方「浏览器程序化伴奏渲染」生成真实 WAV，或在「模型中心」配置你的自托管后端地址。'
            : 'Browser Local Mode active: no self-hosted FastAPI + ACE-Step GPU backend connected. Use Browser Procedural WAV Synth now, or configure your backend URL in Model Hub.',
        )
        return
      }
      const res = await submitGenerationJob({
        prompt: `${prompt} | Style: ${style} | Mood: ${mood} | Structure: ${structure.join('-')}`,
        lyrics: instrumental ? '' : lyrics,
        bpm,
        key: keySig,
        duration_sec: durationSec,
        seed,
        mode: 'backing_track',
      })
      if (res) {
        addJob(res.job)
        setStatusNotice(
          lang === 'zh'
            ? `已创建后端任务 ${res.job.id}（状态：${res.job.status}）。${res.honest_notice}`
            : `Created backend job ${res.job.id} (status: ${res.job.status}). ${res.honest_notice}`,
        )
      }
    } catch {
      setStatusNotice(
        lang === 'zh'
          ? '后端请求失败：请检查自托管 FastAPI 服务与 GPU Worker 状态。'
          : 'Backend submission failed: verify your self-hosted FastAPI and GPU worker status.',
      )
    } finally {
      setBusyMsg('')
    }
  }

  async function handleUploadTrack(file: File) {
    setBusyMsg(lang === 'zh' ? '正在解码音频并写入本地 IndexedDB 曲库…' : 'Decoding audio into local library…')
    try {
      const buf = await decodeBlobToAudioBuffer(file)
      const wavBlob = encodeWavBlob(buf)
      const waveform = extractWaveformPeaks(buf, 64)
      const track: LibraryTrack = {
        id: `upl_${Date.now().toString(36)}`,
        title: file.name.replace(/\.[^.]+$/, ''),
        artist: 'Local Upload',
        sourceType: 'user_upload',
        bpm,
        musicKey: keySig,
        durationSec: Number(buf.duration.toFixed(2)),
        lyrics: '',
        tags: ['upload', 'wav'],
        folder: 'Uploads',
        favorite: false,
        waveform,
        mimeType: 'audio/wav',
        audioBlob: wavBlob,
        createdAt: new Date().toISOString(),
      }
      await saveTrackToLibrary(track)
      setSelectedId(track.id)
      setTrimStart(0)
      setTrimEnd(Number(buf.duration.toFixed(1)))
      playTrack(track)
    } catch {
      setStatusNotice(
        lang === 'zh' ? '音频解码失败，请上传标准 WAV/MP3/OGG 文件。' : 'Could not decode audio file.',
      )
    } finally {
      setBusyMsg('')
    }
  }

  async function applyDspOperation(op: 'denoise' | 'normalize' | 'trim') {
    if (!selectedTrack?.audioBlob) return
    setBusyMsg(lang === 'zh' ? '正在执行浏览器端 DSP 处理…' : 'Running browser DSP processing…')
    try {
      const srcBuf = await decodeBlobToAudioBuffer(selectedTrack.audioBlob)
      let outBuf: AudioBuffer
      let suffix: string
      if (op === 'denoise') {
        outBuf = await denoiseAudioBuffer(srcBuf)
        suffix = 'Denoised (90Hz HPF)'
      } else if (op === 'normalize') {
        outBuf = normalizeAudioBuffer(srcBuf, -1.0)
        suffix = 'Normalized (-1 dBFS)'
      } else {
        outBuf = trimAudioBuffer(srcBuf, trimStart, trimEnd)
        suffix = `Trimmed (${trimStart.toFixed(1)}s-${trimEnd.toFixed(1)}s)`
      }
      const wavBlob = encodeWavBlob(outBuf)
      const nextTrack: LibraryTrack = {
        ...selectedTrack,
        id: `dsp_${Date.now().toString(36)}`,
        title: `${selectedTrack.title} · ${suffix}`,
        durationSec: Number(outBuf.duration.toFixed(2)),
        createdAt: new Date().toISOString(),
        tags: [...new Set([...selectedTrack.tags, op])],
        audioBlob: wavBlob,
        waveform: extractWaveformPeaks(outBuf, 64),
      }
      await saveTrackToLibrary(nextTrack)
      setSelectedId(nextTrack.id)
      playTrack(nextTrack)
      setStatusNotice(
        lang === 'zh'
          ? `DSP 处理完成，已保存新版本：${nextTrack.title}`
          : `DSP complete — saved new version: ${nextTrack.title}`,
      )
    } catch {
      setStatusNotice(lang === 'zh' ? 'DSP 处理失败。' : 'DSP processing failed.')
    } finally {
      setBusyMsg('')
    }
  }

  async function handleExportVideo() {
    if (!selectedTrack) return
    setExportingVideo(true)
    setStatusNotice('')
    try {
      const { blob, mimeType } = await exportVisualizerVideo({
        title: selectedTrack.title,
        subtitle: `${selectedTrack.artist} · ${selectedTrack.bpm} BPM · ${selectedTrack.musicKey}`,
        waveform: selectedTrack.waveform,
        lyrics: selectedTrack.lyrics || lyrics,
        durationMs: Math.min(8000, Math.max(3000, Math.round(selectedTrack.durationSec * 1000))),
      })
      const ext = mimeType.includes('mp4') ? 'mp4' : 'webm'
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${selectedTrack.title.replace(/\s+/g, '_')}.${ext}`
      a.click()
      URL.revokeObjectURL(url)
      setStatusNotice(
        lang === 'zh'
          ? `已导出真实音频可视化视频 (.${ext})。`
          : `Exported real visualizer video (.${ext}).`,
      )
    } catch (err) {
      setStatusNotice(
        err instanceof Error
          ? err.message
          : lang === 'zh'
            ? '当前浏览器不支持 MediaRecorder 视频录制。'
            : 'Video export unsupported in this browser.',
      )
    } finally {
      setExportingVideo(false)
    }
  }

  function downloadSelectedWav() {
    if (!selectedTrack?.audioBlob) return
    const url = URL.createObjectURL(selectedTrack.audioBlob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${selectedTrack.title.replace(/\s+/g, '_')}.wav`
    a.click()
    URL.revokeObjectURL(url)
  }

  // ---- 壳层接线: 走带条时间 = 全局播放器真实时钟; 播放头只在选中轨 = 当前轨时显示 ----
  // ---- Shell wiring: transport clock = real global-player clock; playhead only when selected === current
  const sameAsPlaying = Boolean(selectedTrack && currentTrack && selectedTrack.id === currentTrack.id)
  const playheadRatio = sameAsPlaying && duration > 0 ? currentTime / duration : null

  // ---- 快捷键: 空格 = 播放/暂停(input 聚焦时不劫持) ----
  // ---- Hotkey: space toggles playback (never while typing) ----
  useHotkeys([{ key: ' ' }], [() => togglePlay()])

  // ---- Ctrl+K 命令面板: 索引本页真实动作(不做任何假动作) ----
  // ---- Ctrl+K palette: indexes this page's real actions only ----
  const commands: CommandItem[] = [
    { id: 'render-wav', label: lang === 'zh' ? '渲染浏览器程序化 WAV' : 'Render Browser Procedural WAV', hint: 'LOCAL', run: () => void handleRenderBrowserSynth() },
    { id: 'submit-gpu', label: lang === 'zh' ? '提交 ACE-Step GPU 任务' : 'Submit ACE-Step GPU Job', hint: 'GPU', run: () => void handleSubmitGpuJob() },
    { id: 'dsp-denoise', label: lang === 'zh' ? '降噪 (90Hz HPF)' : 'Denoise (90Hz HPF)', run: () => void applyDspOperation('denoise') },
    { id: 'dsp-normalize', label: lang === 'zh' ? '响度标准化 (-1 dBFS)' : 'Normalize (-1 dBFS)', run: () => void applyDspOperation('normalize') },
    { id: 'dsp-trim', label: lang === 'zh' ? '按当前区间裁剪' : 'Trim to current range', run: () => void applyDspOperation('trim') },
    { id: 'export-wav', label: lang === 'zh' ? '导出 16-bit PCM WAV' : 'Export 16-bit PCM WAV', run: downloadSelectedWav },
    {
      id: 'export-lrc',
      label: lang === 'zh' ? '导出 LRC 歌词' : 'Export LRC lyrics',
      run: () => {
        if (!selectedTrack) return
        triggerFileDownload(
          `${selectedTrack.title.replace(/\s+/g, '_')}.lrc`,
          buildLyricsLrc(selectedTrack.title, selectedTrack.lyrics || lyrics, selectedTrack.durationSec),
          'text/plain;charset=utf-8',
        )
      },
    },
    {
      id: 'export-srt',
      label: lang === 'zh' ? '导出 SRT 字幕' : 'Export SRT subtitles',
      run: () => {
        if (!selectedTrack) return
        triggerFileDownload(
          `${selectedTrack.title.replace(/\s+/g, '_')}.srt`,
          buildLyricsSrt(selectedTrack.lyrics || lyrics, selectedTrack.durationSec),
          'text/plain;charset=utf-8',
        )
      },
    },
    { id: 'export-video', label: lang === 'zh' ? '导出可视化视频' : 'Export visualizer video', hint: 'WEBM', run: () => void handleExportVideo() },
    { id: 'toggle-play', label: lang === 'zh' ? '播放 / 暂停当前音轨' : 'Play / pause current track', hint: 'SPACE', run: () => togglePlay() },
  ]

  // ---- 面板头元信息(mono) ----
  const headMeta = (txt: string) => <span className="tabular-metrics text-[10px] text-silver-meta">{txt}</span>

  // ---- 左栏: 创作参数(原逻辑原控件, 仅换装) ----
  const leftPane = (
    <section className="vs-panel flex h-full flex-col">
      <div className="vs-panel-head">
        <span>{lang === 'zh' ? '01 · 创作参数与曲式' : '01 · Composition & Structure'}</span>
        {headMeta(`${structure.length}·${durationSec}s`)}
      </div>
      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        <label className="flex items-center gap-1.5 text-xs text-silver-meta">
          <input
            type="checkbox"
            checked={instrumental}
            onChange={(e) => setInstrumental(e.target.checked)}
            className="accent-primary-container"
          />
          <span>{lang === 'zh' ? '纯乐器' : 'Instrumental'}</span>
        </label>

        <div>
          <label className="vs-readout-label" htmlFor="studio-title-field">
            {lang === 'zh' ? '作品标题' : 'Track Title'}
          </label>
          <input
            id="studio-title-field"
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
          />
        </div>

        <div>
          <label className="vs-readout-label" htmlFor="studio-prompt-field">
            {lang === 'zh' ? '音乐描述提示词 (Prompt)' : 'Music Prompt'}
          </label>
          <textarea
            id="studio-prompt-field"
            rows={3}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs leading-relaxed"
          />
        </div>

        <div className="grid grid-cols-2 gap-2.5">
          <div>
            <label className="vs-readout-label" htmlFor="studio-style-field">{lang === 'zh' ? '风格' : 'Style'}</label>
            <select
              id="studio-style-field"
              value={style}
              onChange={(e) => setStyle(e.target.value)}
              className="studio-input mt-1 w-full rounded-lg px-2.5 py-2 text-xs"
            >
              {STYLES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="vs-readout-label" htmlFor="studio-mood-field">{lang === 'zh' ? '情绪' : 'Mood'}</label>
            <select
              id="studio-mood-field"
              value={mood}
              onChange={(e) => setMood(e.target.value)}
              className="studio-input mt-1 w-full rounded-lg px-2.5 py-2 text-xs"
            >
              {MOODS.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* 参数四联读数: 一行等分四格共享 1px 缝, 不做成四张卡片 (Blackmagic 四联) */}
        {/* Quad readout strip: four cells sharing 1px seams */}
        <div className="vs-strip grid grid-cols-4">
          <div className="p-2">
            <label className="vs-readout-label" htmlFor="studio-bpm-field">BPM</label>
            <input
              id="studio-bpm-field"
              type="number"
              min={50}
              max={180}
              value={bpm}
              onChange={(e) => setBpm(Number(e.target.value) || 96)}
              className="studio-input mt-1 w-full rounded-lg px-2 py-1.5 text-xs tabular-metrics"
            />
          </div>
          <div className="p-2">
            <label className="vs-readout-label" htmlFor="studio-key-field">{lang === 'zh' ? '调性' : 'Key'}</label>
            <select
              id="studio-key-field"
              value={keySig}
              onChange={(e) => setKeySig(e.target.value)}
              className="studio-input mt-1 w-full rounded-lg px-1.5 py-1.5 text-xs"
            >
              {KEYS.map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
          </div>
          <div className="p-2">
            <label className="vs-readout-label" htmlFor="studio-dur-field">{lang === 'zh' ? '时长(s)' : 'Sec'}</label>
            <input
              id="studio-dur-field"
              type="number"
              min={4}
              max={30}
              value={durationSec}
              onChange={(e) => setDurationSec(Math.max(4, Math.min(30, Number(e.target.value) || 12)))}
              className="studio-input mt-1 w-full rounded-lg px-2 py-1.5 text-xs tabular-metrics"
            />
          </div>
          <div className="p-2">
            <label className="vs-readout-label" htmlFor="studio-seed-field">Seed</label>
            <input
              id="studio-seed-field"
              type="number"
              value={seed}
              onChange={(e) => setSeed(Number(e.target.value) || 1)}
              className="studio-input mt-1 w-full rounded-lg px-2 py-1.5 text-xs tabular-metrics"
            />
          </div>
        </div>

        {/* Song Structure Builder */}
        <div>
          <div className="vs-readout-label mb-1.5">
            {lang === 'zh' ? '曲式段落 (点击开关)' : 'Song Structure Blocks'}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {STRUCTURE_BLOCKS.map((blk) => {
              const active = structure.includes(blk)
              return (
                <button
                  key={blk}
                  type="button"
                  aria-pressed={active}
                  onClick={() => toggleStructureBlock(blk)}
                  className={`vs-segment ${active ? 'vs-segment-active' : 'border border-outline-variant/50'}`}
                >
                  {blk}
                </button>
              )
            })}
          </div>
        </div>

        {!instrumental && (
          <div>
            <label className="vs-readout-label" htmlFor="studio-lyrics-field">
              {lang === 'zh' ? '歌词与段落标签 (支持 LRC / SRT 导出)' : 'Lyrics (LRC / SRT Export)'}
            </label>
            <textarea
              id="studio-lyrics-field"
              rows={4}
              value={lyrics}
              onChange={(e) => setLyrics(e.target.value)}
              className="studio-input mt-1 w-full rounded-lg px-3 py-2 font-mono text-xs"
            />
          </div>
        )}

        {/* Explicit Dual Synthesis Actions */}
        <div className="space-y-2 pt-1">
          <button
            type="button"
            onClick={handleRenderBrowserSynth}
            disabled={Boolean(busyMsg)}
            className="btn-primary w-full justify-center"
            data-testid="studio-render-local"
          >
            <Icon name="waves" className="text-[18px]" />
            <span>
              {lang === 'zh'
                ? '浏览器程序化 WAV 合成（本地立即可用）'
                : 'Render Browser Procedural WAV (Local)'}
            </span>
          </button>
          <button
            type="button"
            onClick={handleSubmitGpuJob}
            disabled={Boolean(busyMsg)}
            className="btn-secondary w-full justify-center text-xs"
            data-testid="studio-submit-gpu"
          >
            <Icon name="memory" className="text-[16px]" />
            <span>
              {backendHealth
                ? lang === 'zh'
                  ? '提交 ACE-Step 1.5 GPU 队列'
                  : 'Submit ACE-Step 1.5 GPU Job'
                : lang === 'zh'
                  ? 'ACE-Step 1.5 GPU 后端未连接（查看状态）'
                  : 'ACE-Step 1.5 GPU Offline (Check)'}
            </span>
          </button>
        </div>
      </div>
    </section>
  )

  // ---- 右侧: 时间轴 + 曲库(上) 与 DSP 导出(下) 纵向堆叠 ----
  const rightPane = (
    <div className="flex h-full min-w-0 flex-col gap-2.5">
      {/* Transport Bar: 全局播放器真实时钟(播放头只作用于当前轨) */}
      {/* Transport: real global-player clock (playhead only for the current track) */}
      <TransportBar
        playing={isPlaying}
        canPlay={Boolean(currentTrack)}
        onPlayPause={togglePlay}
        timeSec={sameAsPlaying ? currentTime : null}
        durationSec={sameAsPlaying ? duration : selectedTrack?.durationSec ?? null}
        label={lang === 'zh' ? '曲库走带控制' : 'Library transport'}
      />

      <section className="vs-panel flex min-h-0 flex-1 flex-col">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? '02 · 段落时间轴与曲库' : '02 · Arrangement Timeline & Library'}</span>
          {headMeta(`${filteredTracks.length}/${tracks.length}`)}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          {/* 段落时间轴: 真实结构段落与时长换算(非伪造对齐) */}
          {/* Section timeline: real structure blocks with honest duration math */}
          <div className="vs-strip flex overflow-x-auto">
            {structure.map((blk, i) => (
              <div key={`${blk}-${i}`} className="flex min-w-[76px] flex-1 flex-col justify-between px-2.5 py-2">
                <span className="text-[11px] font-semibold text-primary">{blk}</span>
                <span className="tabular-metrics mt-1 text-[10px] text-silver-meta">
                  {((durationSec / structure.length) * i).toFixed(1)}s
                </span>
              </div>
            ))}
          </div>

          {/* 选中轨波形: 真实 extractWaveformPeaks 峰值 + 播放头(点击跳转当前轨) */}
          {/* Selected-track waveform: real peaks + playhead (click seeks current track) */}
          <div className="mt-3">
            {selectedTrack ? (
              <WaveformCanvas
                peaks={selectedTrack.waveform}
                playheadRatio={playheadRatio}
                height={64}
                onSeekRatio={
                  sameAsPlaying
                    ? (r) => {
                        if (duration > 0) seekTo(r * duration)
                      }
                    : undefined
                }
                label={selectedTrack.title}
              />
            ) : (
              <WaveformCanvas peaks={[]} height={64} label={lang === 'zh' ? '空波形' : 'Empty waveform'} />
            )}
            {selectedTrack && (
              <div className="vs-hairline-row mt-1 text-[11px]">
                <span className="text-silver-meta">{selectedTrack.title}</span>
                <span className="tabular-metrics text-on-surface">
                  {selectedTrack.durationSec.toFixed(2)}s · {selectedTrack.bpm} BPM · {selectedTrack.musicKey}
                </span>
              </div>
            )}
          </div>

          {/* Search & Filter */}
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label={lang === 'zh' ? '搜索曲库' : 'Search library'}
              placeholder={lang === 'zh' ? '搜索曲库标题或标签…' : 'Search tracks or tags…'}
              className="studio-input min-w-[160px] flex-1 rounded-lg px-3 py-1.5 text-xs"
            />
            <div className="flex rounded border border-outline-variant/50">
              {(['all', 'favorites', 'synth', 'practice', 'upload'] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  aria-pressed={filter === f}
                  onClick={() => setFilter(f)}
                  className={`vs-segment ${filter === f ? 'vs-segment-active' : ''}`}
                >
                  {f === 'all'
                    ? lang === 'zh'
                      ? '全部'
                      : 'All'
                    : f === 'favorites'
                      ? '★'
                      : f === 'synth'
                        ? 'Synth'
                        : f === 'practice'
                          ? lang === 'zh'
                            ? '录音'
                            : 'Practice'
                          : lang === 'zh'
                            ? '导入'
                            : 'Upload'}
                </button>
              ))}
            </div>
          </div>

          {/* Track List: 发丝线行, 不再卡片套卡片 */}
          {/* Track list: hairline rows, no nested cards */}
          <div className="mt-3 max-h-[300px] overflow-y-auto pr-1">
            {filteredTracks.length === 0 ? (
              <div className="vs-well p-6 text-center text-xs text-silver-meta" data-testid="studio-library-empty">
                {lang === 'zh'
                  ? '本地曲库为空。点击左侧「浏览器程序化 WAV 合成」或右上角「导入音频」创建第一条真实音轨。'
                  : 'Your IndexedDB track library is empty. Click Render Browser Procedural WAV or Import Audio to begin.'}
              </div>
            ) : (
              <ul>
                {filteredTracks.map((tr) => {
                  const isSel = selectedTrack?.id === tr.id
                  return (
                    <li key={tr.id}>
                      <div
                        role="button"
                        tabIndex={0}
                        onClick={() => {
                          setSelectedId(tr.id)
                          setTrimStart(0)
                          setTrimEnd(Number(tr.durationSec.toFixed(1)))
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault()
                            setSelectedId(tr.id)
                            setTrimStart(0)
                            setTrimEnd(Number(tr.durationSec.toFixed(1)))
                          }
                        }}
                        className={`vs-hairline-row cursor-pointer py-2 text-xs transition-colors ${
                          isSel ? 'bg-graphite-elevated shadow-[inset_2px_0_0_0_var(--vs-teal-strong)]' : ''
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="truncate font-semibold text-on-surface">{tr.title}</div>
                          <div className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
                            {tr.sourceType === 'browser_procedural'
                              ? 'Browser Procedural Synth'
                              : tr.sourceType === 'recorded_take'
                                ? 'Practice Recording'
                                : 'Local Upload'}{' '}
                            · {tr.durationSec.toFixed(1)}s · {tr.bpm} BPM
                          </div>
                          {/* 迷你波形(真实峰值采样) */}
                          {tr.waveform.length > 0 && (
                            <div className="mt-1.5 flex h-4 items-end gap-[2px]">
                              {tr.waveform.slice(0, 48).map((pk, idx) => (
                                <span
                                  key={idx}
                                  className="flex-1 rounded-t bg-primary-container/60"
                                  style={{ height: `${Math.max(12, Math.round(pk * 100))}%` }}
                                />
                              ))}
                            </div>
                          )}
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            aria-label={lang === 'zh' ? `播放 ${tr.title}` : `Play ${tr.title}`}
                            onClick={(e) => {
                              e.stopPropagation()
                              playTrack(tr)
                            }}
                            className="flex h-7 w-7 items-center justify-center rounded-full bg-primary-container text-on-primary-fixed"
                          >
                            <Icon name="play_arrow" fill className="text-[16px]" />
                          </button>
                          <button
                            type="button"
                            aria-label={lang === 'zh' ? `收藏 ${tr.title}` : `Favorite ${tr.title}`}
                            aria-pressed={tr.favorite}
                            onClick={(e) => {
                              e.stopPropagation()
                              void toggleTrackFavorite(tr.id)
                            }}
                            className={`rounded p-1 ${tr.favorite ? 'text-amber-glow' : 'text-silver-meta'}`}
                          >
                            <Icon name="star" fill={tr.favorite} className="text-[16px]" />
                          </button>
                          <button
                            type="button"
                            aria-label={lang === 'zh' ? `删除 ${tr.title}` : `Delete ${tr.title}`}
                            onClick={(e) => {
                              e.stopPropagation()
                              void deleteTrackFromLibrary(tr.id)
                            }}
                            className="rounded p-1 text-silver-meta hover:text-error"
                          >
                            <Icon name="delete" className="text-[16px]" />
                          </button>
                        </div>
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </div>
      </section>

      {/* Backend Async Job Queue */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? 'ACE-Step 1.5 GPU 任务队列' : 'ACE-Step 1.5 GPU Job Queue'}</span>
          {headMeta(backendHealth ? `api:${apiBaseUrl.replace(/^https?:\/\//, '')}` : 'offline')}
        </div>
        <div className="p-3 text-xs">
          {jobs.length === 0 ? (
            <p className="text-silver-meta" data-testid="studio-jobs-empty">
              {lang === 'zh'
                ? '暂无 GPU 队列任务。在 SJTU 服务器或自托管主机启动 ACE-Step Worker 后可真实排队生成。'
                : 'No GPU jobs queued. Connect a self-hosted FastAPI + ACE-Step worker to run neural generation.'}
            </p>
          ) : (
            <ul>
              {jobs.slice(0, 4).map((j) => (
                <li key={j.id} className="vs-hairline-row py-1.5 text-xs">
                  <span className="truncate font-mono text-on-surface">{j.id}</span>
                  <span className="inline-flex items-center gap-1.5 text-amber-glow">
                    <span className="vs-status-dot-champagne vs-status-dot" />
                    {j.status}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      {/* RIGHT COLUMN: DSP Post-Processing & Real Exports */}
      <section className="vs-panel">
        <div className="vs-panel-head">
          <span>{lang === 'zh' ? '03 · 音频 DSP 与真实导出' : '03 · Audio DSP & Real Exports'}</span>
          {headMeta(videoMime ? videoMime.replace('video/', '') : 'no-codec')}
        </div>
        <div className="space-y-4 p-4 text-xs">
          {!selectedTrack ? (
            <div className="vs-well p-5 text-silver-meta" data-testid="studio-dsp-empty">
              {lang === 'zh'
                ? '请先在左侧合成或从本地导入一条音轨，即可使用真实降噪、标准化、裁剪及 WAV / LRC / SRT / WebM 导出。'
                : 'Select or synthesize a track to enable real Denoise, Normalize, Trim, and WAV/LRC/SRT/WebM export.'}
            </div>
          ) : (
            <>
              <div className="vs-well p-3">
                <div className="truncate font-semibold text-on-surface">{selectedTrack.title}</div>
                <div className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
                  {selectedTrack.durationSec.toFixed(2)}s · {selectedTrack.bpm} BPM · {selectedTrack.musicKey}
                </div>
                <p className="mt-1.5 text-[11px] text-champagne-strong">{selectedTrack.artist}</p>
              </div>

              {/* DSP Tools */}
              <div className="space-y-2">
                <div className="vs-eyebrow">
                  {lang === 'zh' ? '浏览器真实 DSP 处理（生成新版本）' : 'Browser DSP (Saves New Version)'}
                </div>
                <button
                  type="button"
                  disabled={Boolean(busyMsg)}
                  onClick={() => void applyDspOperation('denoise')}
                  className="btn-secondary w-full justify-start text-xs"
                >
                  <Icon name="cleaning_services" className="text-[16px] text-primary" />
                  <span>{lang === 'zh' ? '基础降噪 (90Hz 高通 + 门限)' : 'Basic Denoise (90Hz HPF + Gate)'}</span>
                </button>
                <button
                  type="button"
                  disabled={Boolean(busyMsg)}
                  onClick={() => void applyDspOperation('normalize')}
                  className="btn-secondary w-full justify-start text-xs"
                >
                  <Icon name="equalizer" className="text-[16px] text-champagne-strong" />
                  <span>{lang === 'zh' ? '响度标准化 (-1.0 dBFS)' : 'Normalize (-1.0 dBFS)'}</span>
                </button>

                {/* Trim */}
                <div className="vs-well space-y-2 p-3">
                  <div className="vs-readout-label">
                    {lang === 'zh' ? '区间裁剪 (秒)' : 'Trim Segment (sec)'}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="number"
                      step={0.5}
                      min={0}
                      max={selectedTrack.durationSec}
                      aria-label={lang === 'zh' ? '裁剪起点秒' : 'Trim start seconds'}
                      value={trimStart}
                      onChange={(e) => setTrimStart(Math.max(0, Number(e.target.value) || 0))}
                      className="studio-input rounded px-2 py-1 text-xs tabular-metrics"
                    />
                    <input
                      type="number"
                      step={0.5}
                      min={0.5}
                      max={selectedTrack.durationSec}
                      aria-label={lang === 'zh' ? '裁剪终点秒' : 'Trim end seconds'}
                      value={trimEnd}
                      onChange={(e) => setTrimEnd(Math.max(trimStart + 0.5, Number(e.target.value) || 1))}
                      className="studio-input rounded px-2 py-1 text-xs tabular-metrics"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={Boolean(busyMsg)}
                    onClick={() => void applyDspOperation('trim')}
                    className="btn-secondary w-full justify-center py-1.5 text-xs"
                  >
                    <Icon name="content_cut" className="text-[15px]" />
                    <span>{lang === 'zh' ? '裁剪并另存新版本' : 'Trim & Save Version'}</span>
                  </button>
                </div>
              </div>

              {/* Real Media Exports */}
              <div className="space-y-2 pt-1">
                <div className="vs-eyebrow">
                  {lang === 'zh' ? '真实文件导出' : 'Real Media Exports'}
                </div>
                <button type="button" onClick={downloadSelectedWav} className="btn-primary w-full justify-center text-xs">
                  <Icon name="download" className="text-[16px]" />
                  <span>{lang === 'zh' ? '导出 16-bit PCM WAV' : 'Export 16-bit PCM WAV'}</span>
                </button>
                <div className="grid grid-cols-3 gap-1.5">
                  <button
                    type="button"
                    onClick={() =>
                      triggerFileDownload(
                        `${selectedTrack.title.replace(/\s+/g, '_')}.txt`,
                        selectedTrack.lyrics || lyrics,
                        'text/plain;charset=utf-8',
                      )
                    }
                    className="btn-secondary justify-center px-2 py-1.5 text-xs"
                  >
                    .TXT
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      triggerFileDownload(
                        `${selectedTrack.title.replace(/\s+/g, '_')}.lrc`,
                        buildLyricsLrc(selectedTrack.title, selectedTrack.lyrics || lyrics, selectedTrack.durationSec),
                        'text/plain;charset=utf-8',
                      )
                    }
                    className="btn-secondary justify-center px-2 py-1.5 text-xs"
                  >
                    .LRC
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      triggerFileDownload(
                        `${selectedTrack.title.replace(/\s+/g, '_')}.srt`,
                        buildLyricsSrt(selectedTrack.lyrics || lyrics, selectedTrack.durationSec),
                        'text/plain;charset=utf-8',
                      )
                    }
                    className="btn-secondary justify-center px-2 py-1.5 text-xs"
                  >
                    .SRT
                  </button>
                </div>

                <button
                  type="button"
                  disabled={!videoMime || exportingVideo}
                  onClick={() => void handleExportVideo()}
                  className="btn-amber w-full justify-center text-xs disabled:opacity-45"
                >
                  <Icon name="movie" className="text-[16px]" />
                  <span>
                    {exportingVideo
                      ? lang === 'zh'
                        ? '正在实时录制可视化视频…'
                        : 'Recording Visualizer Video…'
                      : videoMime
                        ? lang === 'zh'
                          ? '导出波形可视化视频 (.WebM)'
                          : 'Export Visualizer Video (.WebM)'
                        : lang === 'zh'
                          ? '浏览器不支持视频编码'
                          : 'Video Codec Unsupported'}
                  </span>
                </button>
              </div>
            </>
          )}
        </div>
      </section>
    </div>
  )

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="vs-eyebrow mb-1 block">
            {lang === 'zh' ? '工作站 · WORKSTATION' : 'WORKSTATION'}
          </span>
          <h1 className="text-[17px] font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? 'AI 音乐创作与音频 DSP 工作站' : 'AI Music & Audio DSP Studio'}
          </h1>
          <p className="mt-1 text-xs text-on-surface-variant">
            {lang === 'zh'
              ? '专业三栏编曲布局：左侧提示词与曲式结构 · 中栏时间轴、浏览器程序化 WAV 合成与 IndexedDB 曲库 · 右栏 DSP 降噪/标准化/裁剪与多格式导出'
              : '3-column DAW workspace: Left prompt & song structure · Center timeline, Browser Procedural WAV Synth & IndexedDB library · Right DSP & media exports'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <CapabilityTag status={aceStepReady ? 'tested' : 'implemented'} />
          <label className="btn-secondary cursor-pointer text-xs">
            <Icon name="upload_file" className="text-[16px]" />
            <span>{lang === 'zh' ? '导入音频到曲库' : 'Import Audio'}</span>
            <input
              type="file"
              accept="audio/*"
              className="hidden"
              aria-label={lang === 'zh' ? '导入音频文件' : 'Import audio file'}
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void handleUploadTrack(f)
                e.currentTarget.value = ''
              }}
            />
          </label>
        </div>
      </header>

      {/* 状态条: busy / notice(真实消息, 不吞错误) */}
      {/* Status strip: busy / notice (real messages, errors never swallowed) */}
      {(busyMsg || statusNotice) && (
        <div className="vs-panel flex items-center gap-2.5 px-4 py-2.5 text-xs text-on-surface" data-testid="studio-status">
          <span className={`vs-status-dot ${busyMsg ? 'vs-status-dot-champagne' : ''}`} />
          <Icon name={busyMsg ? 'hourglass_top' : 'info'} className="text-[16px] text-primary" />
          <span>{busyMsg || statusNotice}</span>
        </div>
      )}

      {/* ==================== 可调 DAW 工作台 (≥1280px 拖拽调宽, 窄屏纵向堆叠) ==================== */}
      <ResizableSplit
        left={leftPane}
        right={rightPane}
        initialPct={26}
        minPct={18}
        maxPct={40}
        responsive
        ariaLabel={lang === 'zh' ? '创作与时间轴面板' : 'Composition and timeline panels'}
      />

      <CommandPalette commands={commands} kbdHint="Ctrl K" />
    </div>
  )
}
