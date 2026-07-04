import { Link } from 'react-router-dom'
import { useI18n } from '../i18n'
import { Icon } from '../components/Icon'
import { Waveform } from '../components/Waveform'
import { AbstractStudioVisual } from '../components/AbstractStudioVisual'
import { SUSTAIN_WAVE } from '../lib/wave'

export function Home() {
  const { t } = useI18n()
  const h = t.home

  const capabilities = [
    {
      icon: 'graphic_eq',
      title: h.capabilityAcousticsTitle,
      body: h.capabilityAcousticsBody,
      to: '/gallery',
      cta: t.nav.gallery,
      accent: 'text-pitch-curve',
    },
    {
      icon: 'auto_awesome',
      title: h.capabilityStudioTitle,
      body: h.capabilityStudioBody,
      to: '/studio',
      cta: t.nav.studio,
      accent: 'text-amber-glow',
    },
    {
      icon: 'menu_book',
      title: h.capabilityStoryTitle,
      body: h.capabilityStoryBody,
      to: '/story',
      cta: t.nav.story,
      accent: 'text-tertiary',
    },
  ]

  return (
    <>
      {/* Hero */}
      <section className="bg-hero-pattern relative flex min-h-[calc(100vh-5rem)] items-center justify-center overflow-hidden px-4 py-24 md:px-8">
        <div className="bg-grid absolute inset-0 opacity-40" aria-hidden />
        <div className="relative z-10 mx-auto flex max-w-4xl flex-col items-center text-center">
          <div className="glass-panel mb-8 inline-flex items-center gap-2 rounded-full border border-white/10 px-3 py-1.5">
            <Icon name="graphic_eq" size={14} fill className="text-pitch-curve" />
            <span className="font-data-mono text-[12px] uppercase tracking-widest text-on-surface-variant">
              {h.heroBadge}
            </span>
          </div>
          <h1 className="font-headline-xl text-headline-xl text-glow-primary mb-6 text-on-surface">
            {h.heroTitle}
          </h1>
          <p className="font-body-lg text-body-lg mb-12 max-w-2xl text-on-surface-variant">
            {h.heroTagline}
          </p>
          <div className="flex w-full flex-col gap-4 sm:w-auto sm:flex-row">
            <Link
              to="/gallery"
              className="btn-primary-glow font-label-sm text-label-sm flex w-full items-center justify-center gap-2 rounded bg-primary px-8 py-4 font-bold uppercase tracking-wider text-on-primary transition-all duration-300 hover:opacity-90 sm:w-auto"
            >
              <Icon name="analytics" size={18} />
              {h.ctaAnalyze}
            </Link>
            <Link
              to="/studio"
              className="btn-amber-glow font-label-sm text-label-sm flex w-full items-center justify-center gap-2 rounded border border-amber-glow px-8 py-4 font-bold uppercase tracking-wider text-amber-glow transition-all duration-300 hover:bg-amber-glow/10 sm:w-auto"
            >
              <Icon name="auto_awesome" size={18} />
              {h.ctaStudio}
            </Link>
          </div>

          {/* Mini waveform preview */}
          <div className="glass-panel mt-16 hidden h-16 w-full max-w-2xl items-center rounded-xl px-6 sm:flex">
            <Waveform bars={SUSTAIN_WAVE} className="h-10 w-full" barClassName="w-[4px]" />
          </div>
        </div>
      </section>

      {/* Science of Sound */}
      <section className="mx-auto max-w-page px-4 py-24 md:px-8">
        <div className="mb-16">
          <span className="font-data-mono text-data-mono mb-3 block text-silver-meta uppercase">
            {h.scienceEyebrow}
          </span>
          <h2 className="font-headline-lg text-headline-lg mb-4 text-on-surface">{h.scienceTitle}</h2>
          <div className="h-1 w-12 bg-primary" />
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-12">
          <div className="glass-panel relative col-span-1 overflow-hidden rounded-xl p-8 md:col-span-8">
            <div className="absolute right-0 top-0 p-4 opacity-10">
              <Icon name="waves" className="text-6xl text-primary" />
            </div>
            <h3 className="font-headline-md text-headline-md mb-4 text-on-surface">{h.mirTitle}</h3>
            <p className="font-body-md text-body-md mb-6 max-w-xl text-on-surface-variant">
              {h.mirBody}
            </p>
            <div className="flex flex-wrap gap-2">
              <span className="rounded border border-white/5 bg-surface-container-high px-2 py-1 font-data-mono text-[10px] text-pitch-curve">
                {h.tagPitch}
              </span>
              <span className="rounded border border-white/5 bg-surface-container-high px-2 py-1 font-data-mono text-[10px] text-amber-glow">
                {h.tagTimbre}
              </span>
            </div>
          </div>

          <div className="glass-panel col-span-1 flex flex-col justify-between rounded-xl p-8 md:col-span-4">
            <div className="mb-4 flex items-start justify-between">
              <h4 className="font-label-sm text-label-sm text-on-surface-variant">
                {h.metricLabel}
              </h4>
              <Icon name="straighten" className="text-sm text-silver-meta" />
            </div>
            <div>
              <div className="font-headline-lg text-headline-lg mb-1 text-primary">
                {h.metricValue}
                <span className="ml-1 text-sm text-on-surface-variant">{h.metricUnit}</span>
              </div>
              <div className="mt-4 h-1 w-full overflow-hidden rounded bg-graphite-deep">
                <div className="progress-gradient h-full w-[85%]" />
              </div>
              <p className="font-data-mono mt-3 text-[11px] text-silver-meta">{h.metricCaption}</p>
            </div>
          </div>
        </div>
      </section>

      {/* Capabilities */}
      <section className="mx-auto max-w-page px-4 pb-24 md:px-8">
        <div className="mb-12">
          <span className="font-data-mono text-data-mono mb-3 block text-silver-meta uppercase">
            {h.capabilitiesEyebrow}
          </span>
          <h2 className="font-headline-lg text-headline-lg text-on-surface">{h.capabilitiesTitle}</h2>
        </div>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {capabilities.map((c) => (
            <Link
              key={c.title}
              to={c.to}
              className="glass-panel group flex flex-col rounded-xl p-6 transition-all duration-300 hover:border-pitch-curve/40 hover:shadow-[0_0_20px_rgba(0,212,255,0.08)]"
            >
              <Icon name={c.icon} className={`mb-4 text-3xl ${c.accent}`} />
              <h3 className="font-headline-md text-headline-md mb-2 text-on-surface">{c.title}</h3>
              <p className="font-body-md text-body-md mb-6 flex-1 text-on-surface-variant">
                {c.body}
              </p>
              <span className="font-label-sm text-label-sm flex items-center gap-1 text-pitch-curve">
                {c.cta}
                <Icon
                  name="arrow_forward"
                  size={16}
                  className="transition-transform group-hover:translate-x-1"
                />
              </span>
            </Link>
          ))}
        </div>
      </section>

      {/* Portfolio Narrative */}
      <section className="border-b border-white/5 bg-surface-container-low px-4 py-24 md:px-8">
        <div className="mx-auto grid max-w-page grid-cols-1 items-center gap-12 md:grid-cols-2">
          <div className="h-80">
            <AbstractStudioVisual />
          </div>
          <div>
            <span className="font-data-mono text-data-mono mb-3 block text-silver-meta uppercase">
              {h.narrativeEyebrow}
            </span>
            <h2 className="font-headline-lg text-headline-lg mb-6 text-on-surface">
              {h.narrativeTitle}
            </h2>
            <p className="font-body-md text-body-md mb-6 leading-relaxed text-on-surface-variant">
              {h.narrativeBody}
            </p>
            <Link
              to="/story"
              className="font-label-sm text-label-sm inline-flex items-center gap-2 text-amber-glow transition-colors hover:text-tertiary-fixed"
            >
              {h.readJourney}
              <Icon name="arrow_forward" size={16} />
            </Link>
          </div>
        </div>
      </section>
    </>
  )
}
