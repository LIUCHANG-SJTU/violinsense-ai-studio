import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { uploadAudioToBackend } from '../data/api'
import type { RecordingType } from '../data/types'
import { useI18n } from '../i18n'
import { analyzeAudioBuffer, midiToHz, noteNameToMidi } from '../lib/audioEngine'
import { encodeWavBlob, extractWaveformPeaks } from '../lib/audioExport'
import { useStudio } from '../lib/studioStore'

export function Upload() {
  const { lang } = useI18n()
  const navigate = useNavigate()
  const { backendHealth, addLocalAnalysis, localAnalyses, saveTrackToLibrary } = useStudio()

  const [file, setFile] = useState<File | null>(null)
  const [title, setTitle] = useState('')
  const [targetNote, setTargetNote] = useState('A4')
  const [recordingType, setRecordingType] = useState<RecordingType>('single_note')
  const [a4Hz, setA4Hz] = useState(440)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleAnalyze = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!file) return
    setBusy(true)
    setError(null)
    try {
      const displayTitle = title.trim() || file.name.replace(/\.[^.]+$/, '')

      // 1) Try self-hosted FastAPI backend if configured & reachable
      if (backendHealth) {
        const res = await uploadAudioToBackend({
          file,
          title: displayTitle,
          targetNote,
          recordingType,
          a4Hz,
        })
        if (res) {
          addLocalAnalysis(res.analysis)
          navigate(`/analysis/${res.analysis_id}`)
          return
        }
      }

      // 2) Browser-local real Web Audio + YIN DSP analysis (always works offline)
      const arrayBuf = await file.arrayBuffer()
      const AC =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      const ctx = new AC()
      try {
        const decoded = await ctx.decodeAudioData(arrayBuf.slice(0))
        const analysis = analyzeAudioBuffer({
          buffer: decoded,
          title: displayTitle,
          targetNote,
          recordingType,
          a4Hz,
          sourceName: `Uploaded File (${file.name})`,
        })
        addLocalAnalysis(analysis)
        await saveTrackToLibrary({
          id: `upl_${analysis.sample_id}`,
          title: displayTitle,
          artist: 'Local Upload',
          sourceType: 'user_upload',
          bpm: 96,
          musicKey: targetNote,
          durationSec: Number(decoded.duration.toFixed(2)),
          lyrics: '',
          tags: ['upload', targetNote],
          folder: 'Uploads',
          favorite: false,
          waveform: extractWaveformPeaks(decoded, 56),
          mimeType: 'audio/wav',
          audioBlob: encodeWavBlob(decoded),
          createdAt: new Date().toISOString(),
        })
        navigate(`/analysis/${analysis.sample_id}`)
      } finally {
        void ctx.close()
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : lang === 'zh'
            ? '音频解码或分析失败，请上传标准 WAV / MP3 / M4A / OGG 文件。'
            : 'Could not decode or analyze audio file. Please try a standard WAV/MP3/OGG recording.',
      )
    } finally {
      setBusy(false)
    }
  }

  /** Synthesize a calibrated 2.5s expressive A4 vibrato sine buffer so users can verify the real YIN pipeline in 1 click. */
  const runSyntheticCalibrationTake = () => {
    setBusy(true)
    setError(null)
    try {
      const AC =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      const ctx = new AC()
      const sr = 22050
      const duration = 2.4
      const buf = ctx.createBuffer(1, Math.floor(sr * duration), sr)
      const data = buf.getChannelData(0)
      const targetMidi = noteNameToMidi(targetNote)
      const baseHz = midiToHz(targetMidi, a4Hz)
      let phase = 0
      for (let i = 0; i < data.length; i++) {
        const t = i / sr
        const vibEnv = Math.min(1, Math.max(0, (t - 0.2) / 0.3))
        const cents = 4.0 + vibEnv * 26 * Math.sin(2 * Math.PI * 5.8 * t)
        const instHz = baseHz * Math.pow(2, cents / 1200)
        phase += (2 * Math.PI * instHz) / sr
        // Fundamental + 2nd/3rd violin-like harmonics
        data[i] = 0.55 * Math.sin(phase) + 0.22 * Math.sin(2 * phase) + 0.1 * Math.sin(3 * phase)
      }
      const analysis = analyzeAudioBuffer({
        buffer: buf,
        title: `Calibrated ${targetNote} Expressive Vibrato Test`,
        targetNote,
        recordingType: 'single_note',
        a4Hz,
        sourceName: 'Synthetic Calibration Signal (5.8 Hz Vibrato)',
      })
      void ctx.close()
      addLocalAnalysis(analysis)
      navigate(`/analysis/${analysis.sample_id}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline-lg text-2xl text-on-surface sm:text-3xl">
            {lang === 'zh' ? '音频上传与声学分析' : 'Upload & Analyze Audio'}
          </h1>
          <p className="mt-1 text-sm text-on-surface-variant">
            {backendHealth
              ? lang === 'zh'
                ? `已连接 FastAPI 后端（v${backendHealth.version}）—— 上传后将提交至 POST /api/v1/analysis 执行精准分析。`
                : `Connected to FastAPI backend (v${backendHealth.version}) — submits directly to POST /api/v1/analysis.`
              : lang === 'zh'
                ? '当前未连接后端 —— 自动启用浏览器本地 Web Audio + YIN 声学引擎，音频不离开本机。'
                : 'No backend configured — executes real browser-local Web Audio + YIN pitch & vibrato analysis with zero upload.'}
          </p>
        </div>
        <CapabilityTag status={backendHealth ? 'tested' : 'implemented'} />
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <form onSubmit={handleAnalyze} className="studio-surface space-y-4 rounded-xl p-6 lg:col-span-2">
          <label className="studio-inset flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-outline-variant px-6 py-10 text-center transition-colors hover:border-primary-container/60">
            <Icon name="audio_file" className="mb-2 text-[34px] text-primary" />
            <div className="text-sm font-medium text-on-surface">
              {file
                ? `${file.name} (${(file.size / 1024).toFixed(1)} KB)`
                : lang === 'zh'
                  ? '点击选择 WAV / MP3 / OGG / M4A 单乐器录音'
                  : 'Select a solo WAV / MP3 / OGG / M4A audio recording'}
            </div>
            <div className="mt-1 text-xs text-silver-meta">
              {lang === 'zh'
                ? '单乐器干声效果最佳 · 支持实时计算音高轨迹、音分中心与揉弦速率'
                : 'Solo dry recordings yield highest YIN accuracy · Computes F0 contour, cents center & vibrato'}
            </div>
            <input
              type="file"
              accept="audio/*"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="hidden"
            />
          </label>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-xs text-silver-meta">
              <span>{lang === 'zh' ? '录音标题' : 'Recording Title'}</span>
              <input
                type="text"
                placeholder={lang === 'zh' ? '例如：A4 长弓空弦练习' : 'e.g. A4 Long Bow Sustain'}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="studio-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </label>
            <label className="space-y-1 text-xs text-silver-meta">
              <span>{lang === 'zh' ? '目标音高 (如 A4 / G3)' : 'Target Note (e.g. A4 / G3)'}</span>
              <input
                type="text"
                value={targetNote}
                onChange={(e) => setTargetNote(e.target.value)}
                className="studio-input tabular-metrics w-full rounded-lg px-3 py-2 text-sm"
              />
            </label>
            <label className="space-y-1 text-xs text-silver-meta">
              <span>{lang === 'zh' ? '练习类型' : 'Recording Type'}</span>
              <select
                value={recordingType}
                onChange={(e) => setRecordingType(e.target.value as RecordingType)}
                className="studio-input w-full rounded-lg px-3 py-2 text-sm"
              >
                <option value="single_note">Single Note</option>
                <option value="open_string">Open String</option>
                <option value="scale">Scale (nearest semitone)</option>
                <option value="phrase">Phrase (nearest semitone)</option>
              </select>
            </label>
            <label className="space-y-1 text-xs text-silver-meta">
              <span>{lang === 'zh' ? '标准音 A4 基准 (Hz)' : 'A4 Reference (Hz)'}</span>
              <input
                type="number"
                min={415}
                max={450}
                value={a4Hz}
                onChange={(e) => setA4Hz(Number(e.target.value))}
                className="studio-input tabular-metrics w-full rounded-lg px-3 py-2 text-sm"
              />
            </label>
          </div>

          {error && (
            <div className="rounded-lg border border-error-red/40 bg-error-red/10 px-3.5 py-2.5 text-xs text-error">
              {error}
            </div>
          )}

          <div className="flex flex-wrap gap-3 pt-1">
            <button type="submit" disabled={!file || busy} className="btn-primary">
              <Icon name="analytics" className="text-[18px]" />
              <span>
                {busy
                  ? lang === 'zh'
                    ? '分析计算中…'
                    : 'Analyzing…'
                  : lang === 'zh'
                    ? '开始声学分析'
                    : 'Run Acoustic Analysis'}
              </span>
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={runSyntheticCalibrationTake}
              className="btn-secondary"
            >
              <Icon name="science" className="text-[18px]" />
              <span>
                {lang === 'zh' ? '一键合成校准信号测试 YIN 管线' : 'Test YIN Pipeline with Synthetic Vibrato'}
              </span>
            </button>
          </div>
        </form>

        {/* Recent Browser-Analyzed Takes */}
        <div className="studio-surface space-y-3 rounded-xl p-5">
          <h2 className="text-sm font-semibold text-on-surface">
            {lang === 'zh' ? '本机已分析录音记录' : 'Recent Local Analyses'}
          </h2>
          {localAnalyses.length === 0 ? (
            <p className="text-xs text-silver-meta">
              {lang === 'zh'
                ? '上传或录制音频后，报告将保存在本机浏览器以便随时回看。'
                : 'Uploaded or recorded analyses appear here for instant review.'}
            </p>
          ) : (
            <div className="divide-y divide-white/[0.06] text-xs">
              {localAnalyses.slice(0, 8).map((a) => (
                <button
                  key={a.sample_id}
                  type="button"
                  onClick={() => navigate(`/analysis/${a.sample_id}`)}
                  className="flex w-full items-center justify-between py-2.5 text-left transition-colors hover:text-primary"
                >
                  <div>
                    <div className="font-medium text-on-surface">{a.title}</div>
                    <div className="tabular-metrics text-[11px] text-silver-meta">
                      {a.target_note} · {a.engine}
                    </div>
                  </div>
                  <span className="tabular-metrics text-primary">
                    {a.summary.median_cents_error !== null
                      ? `${a.summary.median_cents_error >= 0 ? '+' : ''}${a.summary.median_cents_error}c`
                      : '—'}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
