import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useI18n } from '../i18n'
import { fetchManifest } from '../data/api'
import type { Difficulty, RecordingType, Sample } from '../data/types'
import { Icon } from '../components/Icon'
import { Waveform } from '../components/Waveform'

const RECORDING_TYPES: RecordingType[] = ['single_note', 'open_string', 'scale', 'phrase']
const DIFFICULTIES: Difficulty[] = ['beginner', 'intermediate', 'advanced', 'error']

export function Gallery() {
  const { t } = useI18n()
  const [samples, setSamples] = useState<Sample[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [types, setTypes] = useState<Set<RecordingType>>(new Set())
  const [diffs, setDiffs] = useState<Set<Difficulty>>(new Set())

  useEffect(() => {
    let alive = true
    fetchManifest()
      .then((m) => {
        if (alive) setSamples(m.samples)
      })
      .catch((e) => {
        if (alive) setError(e.message)
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [])

  const typeLabel: Record<RecordingType, string> = {
    single_note: t.gallery.typeSingle,
    open_string: t.gallery.typeOpen,
    scale: t.gallery.typeScale,
    phrase: t.gallery.typePhrase,
  }
  const diffLabel: Record<Difficulty, string> = {
    beginner: t.gallery.diffBeginner,
    intermediate: t.gallery.diffIntermediate,
    advanced: t.gallery.diffAdvanced,
    error: t.gallery.diffError,
  }

  function toggle<T>(set: Set<T>, value: T, update: (s: Set<T>) => void) {
    const next = new Set(set)
    if (next.has(value)) next.delete(value)
    else next.add(value)
    update(next)
  }

  const filtered = useMemo(
    () =>
      samples.filter(
        (s) =>
          (types.size === 0 || types.has(s.recording_type)) &&
          (diffs.size === 0 || diffs.has(s.difficulty)),
      ),
    [samples, types, diffs],
  )

  const isError = (s: Sample) => s.difficulty === 'error'

  return (
    <div className="mx-auto w-full max-w-page flex-1 px-4 py-10 md:px-8">
      <header className="mb-10 border-b border-white/5 pb-8">
        <span className="font-data-mono text-data-mono mb-3 block text-pitch-curve uppercase">
          {t.gallery.eyebrow}
        </span>
        <h1 className="font-headline-xl text-headline-xl mb-3 text-on-surface">{t.gallery.title}</h1>
        <p className="font-body-lg text-body-lg max-w-2xl text-silver-meta">{t.gallery.body}</p>
      </header>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-12">
        {/* Filters */}
        <aside className="glass-panel sticky top-28 h-fit rounded-lg p-6 md:col-span-3">
          <div className="mb-6 flex items-center gap-2">
            <Icon name="tune" className="text-pitch-curve" />
            <h2 className="font-headline-md text-headline-md text-on-surface">{t.gallery.filtersTitle}</h2>
          </div>

          <div className="mb-6">
            <h3 className="font-label-sm text-label-sm mb-3 uppercase tracking-wider text-silver-meta">
              {t.gallery.typeLabel}
            </h3>
            <div className="flex flex-col gap-3">
              {RECORDING_TYPES.map((rt) => (
                <label key={rt} className="group flex cursor-pointer items-center gap-3">
                  <input
                    type="checkbox"
                    checked={types.has(rt)}
                    onChange={() => toggle(types, rt, setTypes)}
                    className="rounded border-white/20 bg-graphite-deep text-pitch-curve focus:ring-pitch-curve"
                  />
                  <span className="font-body-md text-body-md text-on-surface-variant transition-colors group-hover:text-on-surface">
                    {typeLabel[rt]}
                  </span>
                </label>
              ))}
            </div>
          </div>

          <div>
            <h3 className="font-label-sm text-label-sm mb-3 uppercase tracking-wider text-silver-meta">
              {t.gallery.diffLabel}
            </h3>
            <div className="flex flex-col gap-3">
              {DIFFICULTIES.map((d) => (
                <label key={d} className="group flex cursor-pointer items-center gap-3">
                  <input
                    type="checkbox"
                    checked={diffs.has(d)}
                    onChange={() => toggle(diffs, d, setDiffs)}
                    className={`rounded bg-graphite-deep focus:ring-offset-graphite-surface ${
                      d === 'error'
                        ? 'border-white/20 text-error-red focus:ring-error-red'
                        : 'border-white/20 text-pitch-curve focus:ring-pitch-curve'
                    }`}
                  />
                  <span
                    className={`font-body-md text-body-md transition-colors ${
                      d === 'error'
                        ? 'text-error-red group-hover:opacity-80'
                        : 'text-on-surface-variant group-hover:text-on-surface'
                    }`}
                  >
                    {diffLabel[d]}
                  </span>
                </label>
              ))}
            </div>
          </div>

          {(types.size > 0 || diffs.size > 0) && (
            <button
              type="button"
              onClick={() => {
                setTypes(new Set())
                setDiffs(new Set())
              }}
              className="font-label-sm text-label-sm mt-6 text-silver-meta underline-offset-2 hover:text-pitch-curve hover:underline"
            >
              {t.gallery.reset}
            </button>
          )}
        </aside>

        {/* Gallery grid */}
        <section className="grid grid-cols-1 gap-4 md:col-span-9 lg:grid-cols-2">
          {loading && (
            <div className="glass-panel col-span-full rounded-xl p-12 text-center text-silver-meta">
              {t.analysis.loading}
            </div>
          )}
          {error && (
            <div className="glass-panel col-span-full rounded-xl border-l-2 border-l-error-red p-8 text-error-red">
              {error}
            </div>
          )}
          {!loading && !error && filtered.length === 0 && (
            <div className="glass-panel col-span-full rounded-xl p-12 text-center text-silver-meta">
              {t.gallery.empty}
            </div>
          )}
          {!loading &&
            !error &&
            filtered.map((s) => (
              <article
                key={s.sample_id}
                className={`glass-panel group flex flex-col rounded-xl p-6 transition-all duration-300 ${
                  isError(s)
                    ? 'border-error/20 hover:border-error-red/50 hover:shadow-[0_0_15px_rgba(255,75,75,0.15)]'
                    : 'hover:border-pitch-curve/30 hover:shadow-[0_0_15px_rgba(0,212,255,0.1)]'
                }`}
              >
                <div className="mb-4 flex items-start justify-between gap-3">
                  <div>
                    <div className="mb-1 flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded border px-1.5 py-0.5 font-data-mono text-[10px] ${
                          isError(s)
                            ? 'border-error-red/30 bg-error-red/20 text-error-red'
                            : 'border-tertiary/30 bg-tertiary/20 text-tertiary'
                        }`}
                      >
                        {typeLabel[s.recording_type].toUpperCase().replace(/ /g, '_')}
                      </span>
                      <h3 className="font-headline-md text-headline-md text-on-surface">{s.title}</h3>
                    </div>
                    <p className="font-label-sm text-label-sm text-silver-meta">{s.source_name}</p>
                  </div>
                  <span
                    className={`shrink-0 rounded border border-white/10 bg-graphite-deep px-2 py-1 font-data-mono text-data-mono ${
                      isError(s) ? 'text-error-red' : 'text-pitch-curve'
                    }`}
                  >
                    {s.duration_sec.toFixed(1)}
                    {t.common.seconds}
                  </span>
                </div>

                <div className="relative mb-5 overflow-hidden rounded border border-white/5 bg-graphite-deep p-4">
                  <div className="h-12">
                    <Waveform
                      bars={s.waveform}
                      className="h-full w-full"
                      colorClassName={isError(s) ? '!bg-error-red' : 'bg-pitch-curve'}
                    />
                  </div>
                </div>

                <div className="mb-5 flex flex-wrap gap-1.5">
                  {s.tags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded border border-white/5 bg-surface-container-high px-2 py-0.5 font-data-mono text-[10px] text-on-surface-variant"
                    >
                      {tag}
                    </span>
                  ))}
                </div>

                <div className="mt-auto flex items-end justify-between gap-3">
                  <div className="min-w-0">
                    <p className="font-label-sm text-label-sm mb-1 text-silver-meta">
                      {t.gallery.targetPitch}
                    </p>
                    <p className="truncate font-data-mono text-data-mono text-on-surface">
                      {s.target_note_or_scale}
                    </p>
                    <p className="font-data-mono mt-1 truncate text-[11px] text-silver-meta">
                      {t.gallery.license}: {s.license}
                    </p>
                  </div>
                  <Link
                    to={`/analysis/${s.sample_id}`}
                    className={`flex shrink-0 items-center gap-2 rounded border font-label-sm text-label-sm px-4 py-2 transition-all duration-200 ${
                      isError(s)
                        ? 'border-error-red/30 bg-error-red/10 text-error-red hover:bg-error-red hover:text-white'
                        : 'border-pitch-curve/30 bg-pitch-curve/10 text-pitch-curve hover:bg-pitch-curve hover:text-on-primary'
                    }`}
                  >
                    {t.gallery.viewAnalysis}
                    <Icon name="arrow_forward" size={16} />
                  </Link>
                </div>
              </article>
            ))}
        </section>
      </div>
    </div>
  )
}
