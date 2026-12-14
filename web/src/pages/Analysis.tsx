import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { PitchCurve } from '../components/PitchCurve'
import { Waveform } from '../components/Waveform'
import { fetchAnalysis } from '../data/api'
import type { Analysis as AnalysisType } from '../data/types'
import { useI18n } from '../i18n'
import { noteNameToMidi, studioSynth } from '../lib/audioEngine'
import { useStudio } from '../lib/studioStore'
import { seededHeights } from '../lib/wave'

function centsColor(cents: number | null) {
  if (cents === null) return 'text-silver-meta'
  const a = Math.abs(cents)
  if (a > 15) return 'text-error-red'
  if (a > 8) return 'text-secondary'
  return 'text-emerald-400'
}

function formatRatio(r: number) {
  return `${Math.round(r * 100)}%`
}

export function Analysis() {
  const { sampleId } = useParams<{ sampleId: string }>()
  const { t, lang } = useI18n()
  const navigate = useNavigate()
  const { setLatestEvidence } = useStudio()
  const [data, setData] = useState<AnalysisType | null>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [playing, setPlaying] = useState(false)

  useEffect(() => {
    if (!sampleId) return
    let alive = true
    setStatus('loading')
    fetchAnalysis(sampleId)
      .then((a) => {
        if (alive) {
          setData(a)
          setStatus('ready')
        }
      })
      .catch(() => {
        if (alive) setStatus('error')
      })
    return () => {
      alive = false
    }
  }, [sampleId])

  function downloadJson() {
    if (!data) return
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${data.sample_id}_analysis.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  function auditionTargetPitch() {
    if (!data) return
    const midi = noteNameToMidi(data.target_note || 'A4')
    studioSynth.playNote(midi, 1.5, 'violin', 0.72)
    setPlaying(true)
    window.setTimeout(() => setPlaying(false), 1500)
  }

  function sendToMaestro() {
    if (!data) return
    setLatestEvidence({
      instrument: 'violin',
      target_note: data.target_note,
      mean_cents_error: data.summary.mean_cents_error,
      std_cents_error: data.summary.std_f0_hz,
      voiced_ratio: data.summary.voiced_ratio,
      vibrato_rate_hz: data.meta?.vibrato?.rate_hz ?? null,
      vibrato_extent_cents: data.meta?.vibrato?.extent_cents ?? null,
      source_label: data.title,
      recorded_at: new Date().toISOString(),
    })
    navigate('/maestro')
  }

  if (status === 'loading') {
    return (
      <div className="flex flex-1 items-center justify-center py-24 text-sm text-silver-meta">
        <span>{t.analysis.loading}</span>
      </div>
    )
  }

  if (status === 'error' || !data) {
    return (
      <div className="py-12">
        <div className="studio-surface rounded-xl border border-error-red/40 p-8">
          <p className="text-sm text-error">{t.analysis.notFound}</p>
          <Link to="/gallery" className="mt-4 inline-block text-xs font-medium text-primary hover:underline">
            ← {t.analysis.backToGallery}
          </Link>
        </div>
      </div>
    )
  }

  const s = data.summary
  const waveformBars = seededHeights(
    data.sample_id.split('').reduce((a, c) => a + c.charCodeAt(0), 0) % 9999,
    28,
    10,
    100,
  )
  const feedbackText = lang === 'zh' ? data.feedback.zh : data.feedback.en
  const badgeStatus =
    data.meta?.execution_surface === 'backend_cpu'
      ? 'tested'
      : data.meta?.execution_surface === 'browser_local'
        ? 'implemented'
        : 'demo_sample'

  const metrics = [
    {
      label: t.analysis.mMeanF0,
      value: s.mean_f0_hz !== null ? s.mean_f0_hz.toFixed(1) : '—',
      unit: s.mean_f0_hz !== null ? t.common.hz : '',
      color: 'text-on-surface',
      bar: null as number | null,
    },
    {
      label: t.analysis.mCents,
      value:
        s.mean_cents_error !== null
          ? `${s.mean_cents_error > 0 ? '+' : ''}${s.mean_cents_error.toFixed(1)}`
          : '—',
      unit: s.mean_cents_error !== null ? 'c' : '',
      color: centsColor(s.mean_cents_error),
      bar: null,
    },
    {
      label: t.analysis.mVoiced,
      value: formatRatio(s.voiced_ratio),
      unit: '',
      color: 'text-primary',
      bar: s.voiced_ratio,
    },
    {
      label: t.analysis.mStability,
      value: formatRatio(s.stable_frames_ratio),
      unit: '',
      color: 'text-on-surface',
      bar: s.stable_frames_ratio,
    },
  ]

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4">
        <Link
          to="/gallery"
          className="inline-flex items-center gap-1 text-xs font-medium text-silver-meta transition-colors hover:text-primary"
        >
          <Icon name="arrow_back" size={16} />
          {t.analysis.backToGallery}
        </Link>
        <CapabilityTag status={badgeStatus} />
      </div>

      {/* Header */}
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline-lg text-2xl text-on-surface sm:text-3xl">{data.title}</h1>
          <p className="tabular-metrics mt-1.5 text-xs text-silver-meta">
            {t.analysis.targetLabel}: {data.target_note} ({data.target_frequency_hz.toFixed(1)} Hz) ·{' '}
            {t.analysis.engineLabel}: {data.engine}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={sendToMaestro} className="btn-primary">
            <Icon name="psychology" className="text-[18px]" />
            <span>{lang === 'zh' ? '发送至 AI 证据导师' : 'Coach with AI Maestro'}</span>
          </button>
          <button type="button" onClick={downloadJson} className="btn-secondary">
            <Icon name="download" size={18} />
            <span>{t.analysis.downloadJson}</span>
          </button>
        </div>
      </header>

      {/* Reference Pitch Audition Bar */}
      <div className="studio-surface flex items-center gap-4 rounded-xl p-4">
        <button
          type="button"
          onClick={auditionTargetPitch}
          aria-label="Audition target reference pitch"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-primary-container text-on-primary-fixed transition-colors hover:bg-primary"
        >
          <Icon name={playing ? 'volume_up' : 'play_arrow'} fill />
        </button>
        <div className="studio-inset relative h-12 flex-1 overflow-hidden rounded">
          <div className="absolute inset-0 px-1 opacity-75">
            <Waveform
              bars={waveformBars}
              className="h-full w-full"
              barClassName="w-[3px]"
              colorClassName={playing ? 'bg-primary-container' : 'bg-silver-meta'}
            />
          </div>
        </div>
        <div className="tabular-metrics w-24 shrink-0 text-right text-xs text-silver-meta">
          {data.duration_sec.toFixed(1)} {t.common.seconds}
        </div>
      </div>

      {/* Main Grid */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <div className="flex flex-col gap-5 xl:col-span-8">
          {/* Pitch Curve */}
          <div className="studio-surface flex h-[360px] flex-col rounded-xl p-5">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-on-surface">{t.analysis.chartTitle}</h2>
              <span className="tabular-metrics text-[11px] text-silver-meta">{t.analysis.chartCaption}</span>
            </div>
            <div className="studio-inset relative flex-1 overflow-hidden rounded-lg">
              <PitchCurve
                points={data.pitch_curve.map((p) => ({ time: p.time, cents: p.cents }))}
                playhead={playing ? 0.5 : undefined}
              />
              <div className="tabular-metrics absolute left-2 top-2 text-[10px] text-silver-meta">
                {t.analysis.axisHigh}
              </div>
              <div className="tabular-metrics absolute bottom-2 left-2 text-[10px] text-silver-meta">
                {t.analysis.axisLow}
              </div>
            </div>
          </div>

          {/* Primary Metrics */}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {metrics.map((m) => (
              <div key={m.label} className="studio-surface flex flex-col justify-between rounded-xl p-4">
                <span className="text-[11px] font-medium text-silver-meta">{m.label}</span>
                <span className={`tabular-metrics mt-2 text-2xl font-semibold ${m.color}`}>
                  {m.value}
                  {m.unit && <span className="ml-1 text-xs font-normal text-silver-meta">{m.unit}</span>}
                </span>
                {m.bar !== null && (
                  <div className="mt-2 h-1 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      className="h-full bg-primary-container"
                      style={{ width: `${Math.round(m.bar * 100)}%` }}
                    />
                  </div>
                )}
              </div>
            ))}
          </div>

          {/* Secondary Stats + Vibrato */}
          <div className="studio-surface tabular-metrics flex flex-wrap gap-x-6 gap-y-2 rounded-xl p-4 text-xs text-silver-meta">
            <span>
              {t.analysis.mMedianCents}:{' '}
              <span className="text-on-surface">
                {s.median_cents_error !== null
                  ? `${s.median_cents_error > 0 ? '+' : ''}${s.median_cents_error.toFixed(1)} c`
                  : '—'}
              </span>
            </span>
            <span>
              {t.analysis.mStdF0}:{' '}
              <span className="text-on-surface">
                {s.std_f0_hz !== null ? `${s.std_f0_hz.toFixed(2)} ${t.common.hz}` : '—'}
              </span>
            </span>
            {data.meta?.vibrato?.detected && (
              <span className="text-primary">
                Vibrato: {data.meta.vibrato.rate_hz} Hz · ±{data.meta.vibrato.extent_cents} c
              </span>
            )}
          </div>

          {/* Grounded Feedback */}
          <div className="studio-surface rounded-xl border border-amber-glow/35 bg-amber-glow/[0.06] p-5">
            <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-secondary">
              <Icon name="lightbulb" className="text-[18px]" />
              <span>{t.analysis.feedbackLabel}</span>
            </div>
            <p className="text-sm leading-relaxed text-on-surface">{feedbackText}</p>
          </div>
        </div>

        {/* Right Rail: Physics & Provenance */}
        <div className="flex flex-col gap-5 xl:col-span-4">
          <div className="studio-surface rounded-xl p-5">
            <div className="mb-2 flex items-center gap-2">
              <Icon name="school" className="text-primary" />
              <h3 className="text-sm font-semibold text-on-surface">{t.analysis.physicsTitle}</h3>
            </div>
            <p className="text-xs leading-relaxed text-on-surface-variant">{t.analysis.physicsBody}</p>
            <div className="studio-inset mt-4 rounded-lg p-3.5">
              <div className="text-[11px] font-medium text-silver-meta">{t.analysis.confidence}</div>
              <div className="mt-2 flex items-center gap-3">
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-outline-variant/40">
                  <div
                    className="h-full bg-primary-container"
                    style={{ width: `${Math.round(s.voiced_ratio * 100)}%` }}
                  />
                </div>
                <span className="tabular-metrics text-xs text-primary">{s.voiced_ratio.toFixed(2)}</span>
              </div>
            </div>
          </div>

          <div className="studio-surface rounded-xl p-5">
            <div className="mb-3 flex items-center gap-2">
              <Icon name="verified" className="text-secondary" />
              <h3 className="text-sm font-semibold text-on-surface">{t.analysis.sourceCardTitle}</h3>
            </div>
            <dl className="space-y-3 text-xs">
              <div>
                <dt className="text-[11px] uppercase text-silver-meta">{t.gallery.source}</dt>
                <dd className="mt-0.5 text-on-surface-variant">{data.source.source_name}</dd>
              </div>
              <div>
                <dt className="text-[11px] uppercase text-silver-meta">{t.gallery.license}</dt>
                <dd className="mt-0.5 text-on-surface-variant">{data.source.license}</dd>
              </div>
              <div>
                <dt className="text-[11px] uppercase text-silver-meta">{t.gallery.attribution}</dt>
                <dd className="mt-0.5 text-on-surface-variant">{data.source.attribution}</dd>
              </div>
            </dl>
          </div>
        </div>
      </div>
    </div>
  )
}
