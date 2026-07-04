import { useState } from 'react'
import { useI18n } from '../i18n'
import { Icon } from '../components/Icon'

type MockTrack = {
  id: number
  title: string
  key: string
  bpm: number
  mode: 'practice' | 'performance'
  len: string
  when: string
  active?: boolean
  mock?: boolean
}

const KEY_OPTIONS = ['G Minor', 'D Major', 'A Minor', 'E Major', 'C Major', 'B Minor']

function fmtLen(sec: number) {
  const m = Math.floor(sec / 60)
  const s = Math.round(sec % 60)
  return `${m}:${String(s).padStart(2, '0')}`
}

export function Studio() {
  const { t } = useI18n()
  const st = t.studio

  const [prompt, setPrompt] = useState('')
  const [keySig, setKeySig] = useState(KEY_OPTIONS[0])
  const [bpm, setBpm] = useState(72)
  const [duration, setDuration] = useState(120)
  const [mode, setMode] = useState<'practice' | 'performance'>('practice')

  const [tracks, setTracks] = useState<MockTrack[]>([
    { id: 1, title: st.bottomTitle, key: 'G Min', bpm: 72, mode: 'practice', len: '2:00', when: '14:32', active: true },
    { id: 2, title: 'Cinematic Piano (G Minor) — Take 2', key: 'G Min', bpm: 70, mode: 'practice', len: '2:00', when: '14:28' },
    { id: 3, title: 'Orchestral Backing (D Major)', key: 'D Maj', bpm: 85, mode: 'performance', len: '3:45', when: 'Yesterday' },
  ])

  function handleGenerate() {
    const title = prompt.trim().slice(0, 48) || 'Untitled Accompaniment'
    const next: MockTrack = {
      id: Date.now(),
      title: `${title} — ${st.mockBadge}`,
      key: keySig.replace(' Minor', ' Min').replace(' Major', ' Maj'),
      bpm,
      mode,
      len: fmtLen(duration),
      when: st.mockBadge,
      mock: true,
    }
    setTracks((prev) => [next, ...prev])
  }

  return (
    <div className="mx-auto w-full max-w-page flex-1 px-4 py-10 md:px-8">
      {/* Header */}
      <header className="mb-8 border-b border-white/5 pb-8">
        <span className="font-data-mono text-data-mono mb-3 block text-amber-glow uppercase">
          {st.eyebrow}
        </span>
        <h1 className="font-headline-xl text-headline-xl mb-3 text-on-surface">{st.title}</h1>
        <p className="font-body-lg text-body-lg max-w-2xl text-silver-meta">{st.subtitle}</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-glow/30 bg-amber-glow/10 px-3 py-1 font-data-mono text-[11px] text-amber-glow">
            <Icon name="memory" size={14} />
            {st.localGpu} · {st.localGpuSoon}
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-surface-container-high px-3 py-1 font-data-mono text-[11px] text-on-surface-variant">
            <Icon name="extension" size={14} />
            {st.aceStepBadge}
          </span>
        </div>
      </header>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left: controls */}
        <div className="flex flex-col gap-4 lg:col-span-5">
          <div className="glass-panel relative overflow-hidden rounded-xl p-6">
            <div className="absolute -right-10 -top-10 h-32 w-32 rounded-full bg-amber-glow/10 blur-[50px]" />
            <h2 className="font-headline-md text-headline-md mb-4 flex items-center gap-2 text-on-surface">
              <Icon name="edit_note" className="text-tertiary" />
              {st.promptTitle}
            </h2>

            <div className="relative mb-6">
              <textarea
                value={prompt}
                onChange={(e) => setPrompt(e.target.value.slice(0, 500))}
                placeholder={st.promptPlaceholder}
                className="h-32 w-full resize-none rounded-lg border border-outline-variant bg-graphite-deep p-4 font-body-md text-on-surface placeholder:text-silver-meta focus:border-pitch-curve focus:outline-none focus:ring-1 focus:ring-pitch-curve"
              />
              <div className="font-data-mono text-data-mono absolute bottom-3 right-3 text-[10px] text-silver-meta">
                {st.promptCount(prompt.length)}
              </div>
            </div>

            <div className="mb-6 grid grid-cols-2 gap-4">
              <div>
                <label className="font-label-sm text-label-sm mb-2 block text-on-surface-variant">
                  {st.keyLabel}
                </label>
                <select
                  value={keySig}
                  onChange={(e) => setKeySig(e.target.value)}
                  className="w-full cursor-pointer appearance-none rounded-lg border border-outline-variant bg-graphite-deep p-2.5 font-data-mono text-data-mono text-on-surface focus:border-pitch-curve focus:outline-none"
                >
                  {KEY_OPTIONS.map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="font-label-sm text-label-sm mb-2 block text-on-surface-variant">
                  {st.tempoLabel} ({st.tempoUnit})
                </label>
                <div className="flex items-center gap-2 rounded-lg border border-outline-variant bg-graphite-deep px-3 py-2 focus-within:border-pitch-curve">
                  <input
                    type="number"
                    min={40}
                    max={208}
                    value={bpm}
                    onChange={(e) => setBpm(Number(e.target.value) || 0)}
                    className="w-full border-none bg-transparent p-0 text-right font-data-mono text-data-mono text-on-surface focus:ring-0 focus:outline-none"
                  />
                  <span className="font-label-sm text-label-sm text-silver-meta">{st.tempoUnit}</span>
                </div>
              </div>
            </div>

            <div className="mb-6">
              <label className="font-label-sm text-label-sm mb-2 block text-on-surface-variant">
                {st.durationLabel}
              </label>
              <input
                type="range"
                min={30}
                max={300}
                step={15}
                value={duration}
                onChange={(e) => setDuration(Number(e.target.value))}
                className="h-1 w-full cursor-pointer appearance-none rounded-lg bg-surface-container-highest accent-pitch-curve"
              />
              <div className="mt-2 flex justify-between font-data-mono text-data-mono text-[12px] text-silver-meta">
                <span>{st.durationShort}</span>
                <span className="text-pitch-curve">{fmtLen(duration)}</span>
                <span>{st.durationLong}</span>
              </div>
            </div>

            <div className="mb-6">
              <label className="font-label-sm text-label-sm mb-3 block text-on-surface-variant">
                {st.modeLabel}
              </label>
              <div className="flex flex-col gap-2">
                {(['practice', 'performance'] as const).map((m) => (
                  <label
                    key={m}
                    className={`flex cursor-pointer items-center gap-3 rounded-lg border p-3 transition-colors ${
                      mode === m
                        ? 'border-pitch-curve bg-pitch-curve/5'
                        : 'border-outline-variant hover:border-outline'
                    }`}
                  >
                    <input
                      type="radio"
                      name="mode"
                      checked={mode === m}
                      onChange={() => setMode(m)}
                      className="border-outline-variant bg-graphite-deep text-pitch-curve focus:ring-pitch-curve"
                    />
                    <span>
                      <span className="font-label-sm text-label-sm block text-on-surface">
                        {m === 'practice' ? st.modePractice : st.modePerformance}
                      </span>
                      <span className="font-data-mono mt-0.5 block text-[10px] text-silver-meta">
                        {m === 'practice' ? st.modePracticeDesc : st.modePerformanceDesc}
                      </span>
                    </span>
                  </label>
                ))}
              </div>
            </div>

            <div className="space-y-3">
              <button
                type="button"
                onClick={handleGenerate}
                className="font-label-sm text-label-sm flex w-full items-center justify-center gap-2 rounded-lg bg-primary-container py-3 text-on-primary-container transition-colors hover:bg-primary"
              >
                <Icon name="magic_button" size={18} />
                {st.generateBtn}
              </button>
              <div className="flex items-center justify-center gap-2">
                <span className="rounded bg-amber-glow/15 px-2 py-1 font-data-mono text-[10px] text-amber-glow">
                  {st.mockOnlyBadge}
                </span>
                <span className="font-data-mono text-[10px] text-silver-meta">{st.localGpuSoon}</span>
              </div>
              <div
                title={st.localGpuSoon}
                className="relative flex w-full items-center justify-center gap-2 overflow-hidden rounded-lg border border-outline-variant py-3 font-label-sm text-label-sm text-silver-meta"
              >
                <Icon name="memory" size={18} />
                {st.localGpu}
                <span className="font-data-mono absolute right-3 rounded bg-amber-glow/15 px-1.5 py-0.5 text-[9px] tracking-widest text-amber-glow">
                  {st.localGpuSoon}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Right: library */}
        <div className="lg:col-span-7">
          <div className="glass-panel flex h-full flex-col rounded-xl p-6">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="font-headline-md text-headline-md flex items-center gap-2 text-on-surface">
                <Icon name="library_music" className="text-pitch-curve" />
                {st.libraryTitle}
              </h2>
              <span className="font-data-mono text-[11px] text-silver-meta">{st.libraryMockNote}</span>
            </div>

            <div className="flex-1 space-y-2">
              {tracks.map((tr) => (
                <div
                  key={tr.id}
                  className={`group relative flex cursor-pointer items-center gap-4 overflow-hidden rounded-lg border p-3 transition-colors ${
                    tr.active
                      ? 'border-white/10 bg-surface-container-highest'
                      : 'border-transparent bg-surface-container-low hover:border-white/5 hover:bg-surface-container-highest'
                  }`}
                >
                  {tr.active && <div className="absolute bottom-0 left-0 top-0 w-1 bg-pitch-curve" />}
                  <div className="relative flex h-12 w-12 shrink-0 items-center justify-center rounded bg-graphite-deep">
                    <Icon name={tr.mode === 'practice' ? 'piano' : 'symphony'} className="text-on-surface-variant" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className={`font-label-sm text-label-sm truncate ${tr.active ? 'text-pitch-curve' : 'text-on-surface'}`}>
                      {tr.title}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2">
                      <span className="rounded bg-graphite-elevated px-1.5 py-0.5 font-data-mono text-[11px] text-silver-meta">{tr.key}</span>
                      <span className="rounded bg-graphite-elevated px-1.5 py-0.5 font-data-mono text-[11px] text-silver-meta">{tr.bpm} {st.tempoUnit}</span>
                      <span className="font-data-mono text-[11px] text-silver-meta">
                        {tr.mode === 'practice' ? st.practiceMode : st.performanceMode}
                      </span>
                      {tr.mock && (
                        <span className="rounded bg-amber-glow/15 px-1.5 py-0.5 font-data-mono text-[10px] text-amber-glow">
                          {st.mockBadge}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <div className="font-data-mono text-[12px] text-on-surface-variant">{tr.len}</div>
                    <div className="font-data-mono mt-1 text-[10px] text-silver-meta">{tr.when}</div>
                  </div>
                </div>
              ))}
              {tracks.length === 0 && (
                <div className="rounded-lg border border-dashed border-white/10 p-8 text-center text-silver-meta">
                  {st.libraryEmpty}
                </div>
              )}
            </div>

            {/* Now playing bar (static) */}
            <div className="mt-4 flex items-center gap-4 rounded-lg border-t border-white/5 bg-graphite-deep/60 px-4 py-3">
              <div className="flex h-10 w-10 items-center justify-center rounded bg-surface-container-highest">
                <Icon name="graphic_eq" className="text-pitch-curve" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="font-label-sm text-label-sm truncate text-on-surface">
                  {tracks[0]?.title ?? st.libraryEmpty}
                </div>
                <div className="font-data-mono text-[11px] truncate text-silver-meta">
                  {st.nowPlaying} · {tracks[0]?.mode === 'performance' ? st.performanceMode : st.practiceMode} ·{' '}
                  {tracks[0]?.bpm ?? 72} {st.tempoUnit}
                </div>
              </div>
              <span className="font-data-mono text-[11px] text-silver-meta">
                0:00 / {tracks[0]?.len ?? '2:00'}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
