import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useI18n } from '../i18n'
import { fetchAnalysis } from '../data/api'
import type { Analysis as AnalysisType } from '../data/types'
import { Icon } from '../components/Icon'
import { PitchCurve } from '../components/PitchCurve'
import { Waveform } from '../components/Waveform'
import { seededHeights } from '../lib/wave'

function centsColor(cents: number) {
  const a = Math.abs(cents)
  if (a > 15) return 'text-error-red'
  if (a > 5) return 'text-amber-glow'
  return 'text-on-surface'
}

function formatRatio(r: number) {
  return `${Math.round(r * 100)}%`
}

export function Analysis() {
  const { sampleId } = useParams<{ sampleId: string }>()
  const { t, lang } = useI18n()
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

  if (status === 'loading') {
    return (
      <div className="mx-auto flex w-full max-w-page flex-1 items-center justify-center px-4 py-24 text-silver-meta">
        <span className="animate-pulse">{t.analysis.loading}</span>
      </div>
    )
  }

  if (status === 'error' || !data) {
    return (
      <div className="mx-auto w-full max-w-page flex-1 px-4 py-24">
        <div className="glass-panel rounded-xl border-l-2 border-l-error-red p-8">
          <p className="text-error-red">{t.analysis.notFound}</p>
          <Link to="/gallery" className="font-label-sm text-label-sm mt-4 inline-block text-pitch-curve hover:underline">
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

  const metrics = [
    { label: t.analysis.mMeanF0, value: `${s.mean_f0_hz.toFixed(1)}`, unit: t.common.hz, color: 'text-on-surface', bar: null as number | null },
    { label: t.analysis.mCents, value: `${s.mean_cents_error > 0 ? '+' : ''}${s.mean_cents_error.toFixed(1)}`, unit: 'c', color: centsColor(s.mean_cents_error), bar: null },
    { label: t.analysis.mVoiced, value: formatRatio(s.voiced_ratio), unit: '', color: 'text-pitch-curve', bar: s.voiced_ratio },
    { label: t.analysis.mStability, value: formatRatio(s.stable_frames_ratio), unit: '', color: 'text-on-surface', bar: s.stable_frames_ratio },
  ]

  return (
    <div className="mx-auto w-full max-w-page flex-1 px-4 py-8 md:px-8">
      <Link
        to="/gallery"
        className="font-label-sm text-label-sm mb-6 inline-flex items-center gap-1 text-silver-meta transition-colors hover:text-pitch-curve"
      >
        <Icon name="arrow_back" size={16} />
        {t.analysis.backToGallery}
      </Link>

      {/* Header */}
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-headline-xl text-headline-xl text-on-surface">{data.title}</h1>
          <p className="font-data-mono text-data-mono mt-2 text-silver-meta">
            {t.analysis.targetLabel}: {data.target_note} · {t.analysis.engineLabel}: {data.engine}
          </p>
        </div>
        <div className="flex gap-2">
          <span className="rounded border border-pitch-curve/20 bg-surface-container px-2 py-1 font-data-mono text-data-mono text-[10px] text-pitch-curve">
            {t.analysis.tagF0}
          </span>
          <span className="rounded border border-white/10 bg-surface-container px-2 py-1 font-data-mono text-data-mono text-[10px] text-silver-meta">
            {t.analysis.tagStable}
          </span>
        </div>
      </header>

      {/* Compact player */}
      <div className="glass-panel mb-6 flex items-center gap-4 rounded-lg p-4">
        <button
          type="button"
          onClick={() => setPlaying((p) => !p)}
          aria-label="Play"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-primary text-on-primary transition-shadow hover:shadow-[0_0_10px_rgba(0,212,255,0.5)]"
        >
          <Icon name={playing ? 'pause' : 'play_arrow'} fill />
        </button>
        <div className="relative h-12 flex-1 overflow-hidden rounded border border-white/5 bg-surface-container-low">
          <div className="absolute inset-0 px-1 opacity-60">
            <Waveform bars={waveformBars} className="h-full w-full" barClassName="w-[3px]" colorClassName={playing ? 'bg-pitch-curve' : 'bg-silver-meta'} />
          </div>
          <div className="absolute left-[40%] top-0 bottom-0 z-10 w-px bg-tertiary shadow-[0_0_8px_rgba(255,221,76,0.8)]" />
        </div>
        <div className="font-data-mono text-data-mono w-24 shrink-0 text-right text-silver-meta">
          00:00 / {Math.floor(data.duration_sec / 60)}:{String(Math.round(data.duration_sec % 60)).padStart(2, '0')}
        </div>
      </div>

      {/* Main grid */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <div className="flex flex-col gap-6 xl:col-span-8">
          {/* Pitch curve */}
          <div className="glass-panel flex h-[400px] flex-col rounded-xl p-6">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="font-headline-md text-headline-md text-on-surface">{t.analysis.chartTitle}</h2>
            </div>
            <div className="relative flex-1 overflow-hidden rounded border border-white/5 bg-graphite-deep">
              <PitchCurve
                points={data.pitch_curve.map((p) => ({ time: p.time, cents: p.cents }))}
                playhead={playing ? 0.4 : undefined}
              />
              <div className="absolute left-2 top-2 font-data-mono text-[10px] text-silver-meta">{t.analysis.axisHigh}</div>
              <div className="absolute bottom-2 left-2 font-data-mono text-[10px] text-silver-meta">{t.analysis.axisLow}</div>
              <div className="absolute bottom-2 right-2 font-data-mono text-[10px] text-silver-meta">{t.analysis.chartCaption}</div>
            </div>
          </div>

          {/* Metrics */}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            {metrics.map((m) => (
              <div key={m.label} className="glass-panel flex flex-col justify-between rounded-lg p-4">
                <span className="font-label-sm text-label-sm mb-2 text-silver-meta">{m.label}</span>
                <span className={`font-data-mono text-2xl ${m.color}`}>
                  {m.value}
                  {m.unit && <span className="ml-1 text-sm text-silver-meta">{m.unit}</span>}
                </span>
                {m.bar !== null && (
                  <div className="mt-2 h-1 w-full overflow-hidden rounded-full bg-surface-container-high">
                    <div className="progress-gradient h-full" style={{ width: `${Math.round(m.bar * 100)}%` }} />
                  </div>
                )}
              </div>
            ))}
          </div>

          {/* Secondary stats */}
          <div className="glass-panel flex flex-wrap gap-x-8 gap-y-2 rounded-lg p-4 font-data-mono text-data-mono text-silver-meta">
            <span>{t.analysis.mMedianCents}: <span className="text-on-surface">{s.median_cents_error > 0 ? '+' : ''}{s.median_cents_error.toFixed(1)} c</span></span>
            <span>{t.analysis.mStdF0}: <span className="text-on-surface">{s.std_f0_hz.toFixed(2)} {t.common.hz}</span></span>
            <span>{t.analysis.durationLabel}: <span className="text-on-surface">{data.duration_sec.toFixed(1)} {t.common.seconds}</span></span>
          </div>

          {/* Feedback */}
          <div className="glass-panel rounded-lg border-l-4 border-l-tertiary p-5">
            <div className="mb-2 flex items-center gap-2">
              <Icon name="lightbulb" className="text-[18px] text-tertiary" />
              <span className="font-label-sm text-label-sm text-on-surface">{t.analysis.feedbackLabel}</span>
            </div>
            <p className="font-body-md text-body-md text-on-surface-variant">{feedbackText}</p>
          </div>
        </div>

        {/* Right rail: physics + source */}
        <div className="flex flex-col gap-6 xl:col-span-4">
          <div className="glass-panel flex flex-1 flex-col rounded-xl p-6">
            <div className="mb-3 flex items-center gap-2">
              <Icon name="school" className="text-pitch-curve" />
              <h3 className="font-headline-md text-headline-md text-on-surface">{t.analysis.physicsTitle}</h3>
            </div>
            <p className="font-body-md text-body-md mb-4 text-silver-meta">{t.analysis.physicsBody}</p>
            <div className="mb-6 rounded border border-white/5 bg-surface-container-low p-4">
              <div className="font-label-sm text-label-sm mb-2 text-on-surface">{t.analysis.confidence}</div>
              <div className="flex items-center gap-3">
                <div className="h-1 flex-1 overflow-hidden rounded-full bg-surface-container-high">
                  <div className="h-full bg-primary" style={{ width: `${Math.round(s.voiced_ratio * 100)}%` }} />
                </div>
                <span className="font-data-mono text-data-mono text-primary">{s.voiced_ratio.toFixed(2)}</span>
              </div>
            </div>
            <button
              type="button"
              onClick={downloadJson}
              className="font-label-sm text-label-sm mt-auto flex w-full items-center justify-center gap-2 rounded border border-outline py-3 text-on-surface transition-colors hover:border-pitch-curve hover:text-pitch-curve"
            >
              <Icon name="download" size={18} />
              {t.analysis.downloadJson}
            </button>
          </div>

          {/* Source & license card */}
          <div className="glass-panel rounded-xl p-6">
            <div className="mb-4 flex items-center gap-2">
              <Icon name="verified" className="text-amber-glow" />
              <h3 className="font-headline-md text-headline-md text-on-surface">{t.analysis.sourceCardTitle}</h3>
            </div>
            <dl className="space-y-3 font-data-mono text-data-mono">
              <div>
                <dt className="text-[11px] uppercase text-silver-meta">{t.gallery.source}</dt>
                <dd className="text-on-surface-variant">{data.source.source_name}</dd>
              </div>
              <div>
                <dt className="text-[11px] uppercase text-silver-meta">{t.gallery.license}</dt>
                <dd className="text-on-surface-variant">{data.source.license}</dd>
              </div>
              <div>
                <dt className="text-[11px] uppercase text-silver-meta">{t.gallery.attribution}</dt>
                <dd className="text-on-surface-variant">{data.source.attribution}</dd>
              </div>
            </dl>
            {data.source.can_show_publicly && (
              <div className="mt-4 inline-flex items-center gap-1.5 rounded border border-tertiary/30 bg-tertiary/10 px-2 py-1 font-data-mono text-[11px] text-tertiary">
                <Icon name="public" size={14} />
                {t.gallery.publiclyVisible}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
