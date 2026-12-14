import { useMemo, useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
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

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline-lg text-2xl text-on-surface sm:text-3xl">
            {lang === 'zh' ? 'AI 音乐创作与音频 DSP 工作站' : 'AI Music & Audio DSP Studio'}
          </h1>
          <p className="mt-1 text-sm text-on-surface-variant">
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
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void handleUploadTrack(f)
                e.currentTarget.value = ''
              }}
            />
          </label>
        </div>
      </header>

      {(busyMsg || statusNotice) && (
        <div className="studio-surface flex items-center gap-2.5 rounded-xl border-l-4 border-l-primary-container px-4 py-3 text-xs text-on-surface">
          <Icon name={busyMsg ? 'hourglass_top' : 'info'} className="text-[18px] text-primary" />
          <span>{busyMsg || statusNotice}</span>
        </div>
      )}

      {/* ==================== 3-COLUMN DAW WORKSPACE ==================== */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* LEFT COLUMN: Prompt, Style, Song Structure & Lyrics */}
        <section className="studio-surface space-y-4 rounded-xl p-5 xl:col-span-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-on-surface">
              {lang === 'zh' ? '1. 创作参数与曲式结构' : '1. Composition & Structure'}
            </h2>
            <label className="flex items-center gap-1.5 text-xs text-silver-meta">
              <input
                type="checkbox"
                checked={instrumental}
                onChange={(e) => setInstrumental(e.target.checked)}
                className="accent-primary-container"
              />
              <span>{lang === 'zh' ? '纯乐器' : 'Instrumental'}</span>
            </label>
          </div>

          <div>
            <label className="text-[11px] font-medium text-silver-meta">
              {lang === 'zh' ? '作品标题' : 'Track Title'}
            </label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs"
            />
          </div>

          <div>
            <label className="text-[11px] font-medium text-silver-meta">
              {lang === 'zh' ? '音乐描述提示词 (Prompt)' : 'Music Prompt'}
            </label>
            <textarea
              rows={3}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              className="studio-input mt-1 w-full rounded-lg px-3 py-2 text-xs leading-relaxed"
            />
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            <div>
              <label className="text-[11px] text-silver-meta">{lang === 'zh' ? '风格' : 'Style'}</label>
              <select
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
              <label className="text-[11px] text-silver-meta">{lang === 'zh' ? '情绪' : 'Mood'}</label>
              <select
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

          <div className="grid grid-cols-4 gap-2">
            <div>
              <label className="text-[11px] text-silver-meta">BPM</label>
              <input
                type="number"
                min={50}
                max={180}
                value={bpm}
                onChange={(e) => setBpm(Number(e.target.value) || 96)}
                className="studio-input mt-1 w-full rounded-lg px-2 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="text-[11px] text-silver-meta">{lang === 'zh' ? '调性' : 'Key'}</label>
              <select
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
            <div>
              <label className="text-[11px] text-silver-meta">{lang === 'zh' ? '时长(s)' : 'Sec'}</label>
              <input
                type="number"
                min={4}
                max={30}
                value={durationSec}
                onChange={(e) => setDurationSec(Math.max(4, Math.min(30, Number(e.target.value) || 12)))}
                className="studio-input mt-1 w-full rounded-lg px-2 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="text-[11px] text-silver-meta">Seed</label>
              <input
                type="number"
                value={seed}
                onChange={(e) => setSeed(Number(e.target.value) || 1)}
                className="studio-input mt-1 w-full rounded-lg px-2 py-1.5 text-xs"
              />
            </div>
          </div>

          {/* Song Structure Builder */}
          <div>
            <label className="text-[11px] font-medium text-silver-meta">
              {lang === 'zh' ? '曲式段落 (点击开关)' : 'Song Structure Blocks'}
            </label>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {STRUCTURE_BLOCKS.map((blk) => {
                const active = structure.includes(blk)
                return (
                  <button
                    key={blk}
                    type="button"
                    onClick={() => toggleStructureBlock(blk)}
                    className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
                      active
                        ? 'border-amber-glow bg-amber-glow/15 text-amber-glow'
                        : 'border-outline-variant/50 text-silver-meta hover:text-on-surface'
                    }`}
                  >
                    {blk}
                  </button>
                )
              })}
            </div>
          </div>

          {!instrumental && (
            <div>
              <label className="text-[11px] font-medium text-silver-meta">
                {lang === 'zh' ? '歌词与段落标签 (支持 LRC / SRT 导出)' : 'Lyrics (LRC / SRT Export)'}
              </label>
              <textarea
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
        </section>

        {/* CENTER COLUMN: Timeline + Persistent IndexedDB Library + GPU Job Queue */}
        <section className="space-y-4 xl:col-span-5">
          {/* Section Timeline Preview */}
          <div className="studio-surface rounded-xl p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-on-surface">
                {lang === 'zh' ? '2. 段落时间轴与曲库管理' : '2. Arrangement Timeline & Library'}
              </h2>
              <span className="tabular-metrics text-xs text-silver-meta">
                {structure.length} {lang === 'zh' ? '段落' : 'sections'} · {durationSec}s
              </span>
            </div>

            <div className="studio-inset mt-3 flex gap-1.5 overflow-x-auto rounded-lg p-2.5">
              {structure.map((blk, i) => (
                <div
                  key={`${blk}-${i}`}
                  className="flex min-w-[76px] flex-1 flex-col justify-between rounded-md border border-primary-container/35 bg-primary-container/10 px-2.5 py-2"
                >
                  <span className="text-[11px] font-semibold text-primary">{blk}</span>
                  <span className="tabular-metrics mt-1 text-[10px] text-silver-meta">
                    {((durationSec / structure.length) * i).toFixed(1)}s
                  </span>
                </div>
              ))}
            </div>

            {/* Search & Filter */}
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={lang === 'zh' ? '搜索曲库标题或标签…' : 'Search tracks or tags…'}
                className="studio-input min-w-[160px] flex-1 rounded-lg px-3 py-1.5 text-xs"
              />
              {(['all', 'favorites', 'synth', 'practice', 'upload'] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setFilter(f)}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-medium ${
                    filter === f
                      ? 'bg-primary-container text-on-primary-fixed'
                      : 'border border-outline-variant/50 text-silver-meta'
                  }`}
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

            {/* Track List */}
            <div className="mt-3 max-h-[340px] space-y-2 overflow-y-auto pr-1">
              {filteredTracks.length === 0 ? (
                <div className="studio-inset rounded-lg p-6 text-center text-xs text-silver-meta">
                  {lang === 'zh'
                    ? '本地曲库为空。点击左侧「浏览器程序化 WAV 合成」或右上角「导入音频」创建第一条真实音轨。'
                    : 'Your IndexedDB track library is empty. Click Render Browser Procedural WAV or Import Audio to begin.'}
                </div>
              ) : (
                filteredTracks.map((tr) => {
                  const isSel = selectedTrack?.id === tr.id
                  return (
                    <div
                      key={tr.id}
                      onClick={() => {
                        setSelectedId(tr.id)
                        setTrimStart(0)
                        setTrimEnd(Number(tr.durationSec.toFixed(1)))
                      }}
                      className={`cursor-pointer rounded-lg border p-3 transition-colors ${
                        isSel
                          ? 'border-primary-container bg-primary-container/10'
                          : 'border-outline-variant/40 bg-graphite-surface hover:border-outline-variant'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="truncate text-xs font-semibold text-on-surface">{tr.title}</div>
                          <div className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
                            {tr.sourceType === 'browser_procedural'
                              ? 'Browser Procedural Synth'
                              : tr.sourceType === 'recorded_take'
                                ? 'Practice Recording'
                                : 'Local Upload'}{' '}
                            · {tr.durationSec.toFixed(1)}s · {tr.bpm} BPM
                          </div>
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              playTrack(tr)
                            }}
                            className="flex h-7 w-7 items-center justify-center rounded-full bg-primary-container text-on-primary-fixed"
                            title="Play"
                          >
                            <Icon name="play_arrow" fill className="text-[16px]" />
                          </button>
                          <button
                            type="button"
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

                      {/* Mini Waveform */}
                      {tr.waveform.length > 0 && (
                        <div className="mt-2 flex h-6 items-end gap-[2px]">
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
                  )
                })
              )}
            </div>
          </div>

          {/* Backend Async Job Queue */}
          <div className="studio-surface rounded-xl p-4">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-on-surface">
                {lang === 'zh' ? 'ACE-Step 1.5 GPU 任务队列' : 'ACE-Step 1.5 GPU Job Queue'}
              </span>
              <span className="text-silver-meta">
                {backendHealth ? `API: ${apiBaseUrl}` : lang === 'zh' ? '未连接自托管后端' : 'Backend offline'}
              </span>
            </div>
            {jobs.length === 0 ? (
              <p className="mt-2 text-xs text-silver-meta">
                {lang === 'zh'
                  ? '暂无 GPU 队列任务。在 SJTU 服务器或自托管主机启动 ACE-Step Worker 后可真实排队生成。'
                  : 'No GPU jobs queued. Connect a self-hosted FastAPI + ACE-Step worker to run neural generation.'}
              </p>
            ) : (
              <div className="mt-2 space-y-1.5">
                {jobs.slice(0, 4).map((j) => (
                  <div
                    key={j.id}
                    className="studio-inset flex items-center justify-between rounded-lg px-3 py-2 text-xs"
                  >
                    <span className="truncate font-mono text-on-surface">{j.id}</span>
                    <span className="text-amber-glow">{j.status}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* RIGHT COLUMN: DSP Post-Processing & Real Exports */}
        <section className="studio-surface space-y-4 rounded-xl p-5 xl:col-span-3">
          <h2 className="text-sm font-semibold text-on-surface">
            {lang === 'zh' ? '3. 音频 DSP 处理与真实导出' : '3. Audio DSP & Real Exports'}
          </h2>

          {!selectedTrack ? (
            <div className="studio-inset rounded-lg p-5 text-xs text-silver-meta">
              {lang === 'zh'
                ? '请先在左侧合成或从本地导入一条音轨，即可使用真实降噪、标准化、裁剪及 WAV / LRC / SRT / WebM 导出。'
                : 'Select or synthesize a track to enable real Denoise, Normalize, Trim, and WAV/LRC/SRT/WebM export.'}
            </div>
          ) : (
            <>
              <div className="studio-inset rounded-lg p-3">
                <div className="truncate text-xs font-semibold text-on-surface">{selectedTrack.title}</div>
                <div className="tabular-metrics mt-0.5 text-[11px] text-silver-meta">
                  {selectedTrack.durationSec.toFixed(2)}s · {selectedTrack.bpm} BPM · {selectedTrack.musicKey}
                </div>
                <p className="mt-1.5 text-[11px] text-amber-glow">{selectedTrack.artist}</p>
              </div>

              {/* DSP Tools */}
              <div className="space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-silver-meta">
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
                  <Icon name="equalizer" className="text-[16px] text-amber-glow" />
                  <span>{lang === 'zh' ? '响度标准化 (-1.0 dBFS)' : 'Normalize (-1.0 dBFS)'}</span>
                </button>

                {/* Trim */}
                <div className="studio-inset space-y-2 rounded-lg p-3">
                  <div className="text-[11px] font-medium text-on-surface">
                    {lang === 'zh' ? '区间裁剪 (秒)' : 'Trim Segment (sec)'}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="number"
                      step={0.5}
                      min={0}
                      max={selectedTrack.durationSec}
                      value={trimStart}
                      onChange={(e) => setTrimStart(Math.max(0, Number(e.target.value) || 0))}
                      className="studio-input rounded px-2 py-1 text-xs"
                    />
                    <input
                      type="number"
                      step={0.5}
                      min={0.5}
                      max={selectedTrack.durationSec}
                      value={trimEnd}
                      onChange={(e) => setTrimEnd(Math.max(trimStart + 0.5, Number(e.target.value) || 1))}
                      className="studio-input rounded px-2 py-1 text-xs"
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
                <div className="text-[11px] font-semibold uppercase tracking-wide text-silver-meta">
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
        </section>
      </div>
    </div>
  )
}
