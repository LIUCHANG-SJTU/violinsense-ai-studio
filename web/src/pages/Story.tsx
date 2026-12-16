import { Link } from 'react-router-dom'
import { useI18n } from '../i18n'
import { Icon } from '../components/Icon'
import { AbstractStudioVisual } from '../components/AbstractStudioVisual'
import { Reveal } from '../components/shell/Reveal'

/**
 * Story — V1.0 设计语言 Phase III 换装(DESIGN.md §6 场景 A: 品牌官网语域)。
 * Story — V1.0 Phase III brand-page restyle (Scenario A).
 *
 * 范围 (Scope): 纯视觉重写 — 衬线章节标题(双色标题语法: ink 标题 + champagne/teal
 *   短色杠)、香槟金眉标、发丝线结构、克制的滚动渐显(Reveal, 尊重
 *   prefers-reduced-motion)、色彩全部 token 化(移除 border-white/5 硬编码)。
 *   文案/数据/链接目标零改动; 不引入任何 3D/shader 依赖。
 * Scope: visual rewrite only — serif section titles (dual-tone grammar), champagne
 *   eyebrow, hairline structure, restrained scroll reveal (reduced-motion safe),
 *   all colors on tokens. Copy/data/links unchanged; no 3D/shader dependencies.
 * 规范: web/design/DESIGN.md §2.3(金配额)/§3.3(字阶)/§6(双场景)/§7(动效)。
 * Spec: web/design/DESIGN.md.
 */

function SectionShell({
  index,
  eyebrow,
  title,
  accent,
  children,
}: {
  index: string
  eyebrow: string
  title: string
  accent: 'primary' | 'secondary'
  children: React.ReactNode
}) {
  // 色杠是章节的「身份标记」: teal = 测量/技术章节, champagne = 叙事章节
  // Accent bar marks the section: teal = technical, champagne = narrative
  const bar = accent === 'primary' ? 'bg-pitch-curve' : 'bg-secondary'
  return (
    <Reveal>
      <section className="grid grid-cols-1 gap-4 border-t border-outline-variant/40 py-20 md:grid-cols-12">
        <div className="md:col-span-4">
          <div className="md:sticky md:top-28">
            <h2 className="vs-editorial-title font-headline-md text-headline-md mb-4 text-on-surface">{title}</h2>
            <div className={`mb-6 h-1 w-12 ${bar} opacity-70`} />
            <p className="font-data-mono text-data-mono uppercase text-silver-meta">
              <span className="mr-2 text-on-surface-variant">{index}</span>
              {eyebrow}
            </p>
          </div>
        </div>
        <div className="md:col-span-8">{children}</div>
      </section>
    </Reveal>
  )
}

export function Story() {
  const { t } = useI18n()
  const s = t.story

  const sampleMetrics = [
    { label: s.metricF0, value: '440.000', unit: t.common.hz },
    { label: s.metricCents, value: '0.000', unit: t.common.cents },
    { label: s.metricVoiced, value: '1.00', unit: '' },
  ]

  const pipeline = [
    { name: s.stageIngest, icon: 'audio_file', done: true },
    { name: s.stageF0, icon: 'graphic_eq', done: true },
    { name: s.stageMetrics, icon: 'straighten', done: true },
    { name: s.stageFeedback, icon: 'lightbulb', done: true },
  ]

  return (
    <div className="mx-auto w-full max-w-page flex-1 px-4 pb-24 pt-10 md:px-8">
      {/* Hero — 香槟金眉标(每屏一处金主体) + 衬线双色标题 */}
      {/* Hero — champagne eyebrow (the page's one gold subject) + serif display title */}
      <Reveal>
        <section className="grid grid-cols-1 gap-4 border-b border-outline-variant/40 py-16 md:grid-cols-12">
          <div className="flex flex-col justify-center md:col-span-8">
            <span className="vs-eyebrow vs-eyebrow-champagne mb-6 block">{s.heroBadge}</span>
            <h1 className="font-headline-xl text-headline-xl mb-6 text-on-surface">{s.heroTitle}</h1>
            <p className="font-body-lg text-body-lg max-w-2xl text-on-surface-variant">{s.heroBody}</p>
          </div>
          <div className="h-64 md:col-span-4">
            <AbstractStudioVisual />
          </div>
        </section>
      </Reveal>

      {/* 01 Motivation */}
      <SectionShell index={s.s01} eyebrow={s.s01Eyebrow} title={s.s01Title} accent="secondary">
        <div className="space-y-8">
          <p className="font-body-lg text-body-lg leading-relaxed text-on-surface">{s.s01Body1}</p>
          <p className="font-body-md text-body-md leading-relaxed text-on-surface-variant">{s.s01Body2}</p>
          <blockquote className="my-10 border-l-2 border-pitch-curve pl-6">
            <p className="font-headline-lg text-headline-lg mb-4 text-primary">{s.quote}</p>
            <footer className="font-data-mono text-data-mono text-silver-meta">— {s.quoteAuthor}</footer>
          </blockquote>
        </div>
      </SectionShell>

      {/* 02 Physics */}
      <SectionShell index={s.s02} eyebrow={s.s02Eyebrow} title={s.s02Title} accent="primary">
        <p className="font-body-md text-body-md leading-relaxed text-on-surface-variant">{s.s02Body}</p>
      </SectionShell>

      {/* 03 AI method */}
      <SectionShell index={s.s03} eyebrow={s.s03Eyebrow} title={s.s03Title} accent="primary">
        <p className="font-body-md text-body-md mb-6 leading-relaxed text-on-surface-variant">{s.s03Body}</p>
        <div className="vs-panel my-6 rounded-xl p-6">
          <div className="mb-4 flex items-center justify-between border-b border-outline-variant/40 pb-4">
            <span className="vs-eyebrow">{s.pipelineTitle}</span>
            <span className="font-data-mono text-data-mono text-pitch-curve">F0 · CENTS</span>
          </div>
          <div className="space-y-4">
            {pipeline.map((p) => (
              <div key={p.name} className="vs-hairline-row">
                <span className="flex items-center gap-3 font-body-md text-body-md text-on-surface-variant">
                  <Icon name={p.icon} size={18} className="text-silver-meta" />
                  {p.name}
                </span>
                <Icon name="check_circle" fill className="text-primary" />
              </div>
            ))}
          </div>
        </div>
      </SectionShell>

      {/* 04 Sample result — 示例读数来自样例分析页的真实管线(链接直达) */}
      {/* Sample metrics link straight into the real analysis pipeline */}
      <SectionShell index={s.s04} eyebrow={s.s04Eyebrow} title={s.s04Title} accent="primary">
        <p className="font-body-md text-body-md mb-6 leading-relaxed text-on-surface-variant">{s.s04Body}</p>
        <div className="vs-strip grid grid-cols-1 gap-1 sm:grid-cols-3">
          {sampleMetrics.map((m) => (
            <div key={m.label} className="p-5">
              <span className="vs-readout-label mb-2 block">{m.label}</span>
              <span className="tabular-metrics text-2xl text-pitch-curve">
                {m.value}
                {m.unit && <span className="vs-readout-unit ml-1">{m.unit}</span>}
              </span>
            </div>
          ))}
        </div>
        <Link
          to="/analysis/a4_sustain"
          className="font-label-sm text-label-sm mt-6 inline-flex items-center gap-2 text-champagne-strong hover:text-champagne"
        >
          {t.gallery.viewAnalysis}
          <Icon name="arrow_forward" size={16} />
        </Link>
      </SectionShell>

      {/* 05 Limitations */}
      <SectionShell index={s.s05} eyebrow={s.s05Eyebrow} title={s.s05Title} accent="secondary">
        <ul className="space-y-4">
          {s.s05List.map((item, i) => (
            <li key={i} className="flex items-start gap-3 font-body-md text-body-md text-on-surface-variant">
              <Icon name="remove_circle" size={18} className="mt-1 shrink-0 text-error/70" />
              <span>{item}</span>
            </li>
          ))}
        </ul>
      </SectionShell>

      {/* 06 Next steps */}
      <SectionShell index={s.s06} eyebrow={s.s06Eyebrow} title={s.s06Title} accent="primary">
        <ul className="space-y-4">
          {s.s06List.map((item, i) => (
            <li key={i} className="flex items-start gap-3 font-body-md text-body-md text-on-surface-variant">
              <span className="tabular-metrics mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-pitch-curve/30 bg-pitch-curve/10 text-[11px] text-pitch-curve">
                {i + 1}
              </span>
              <span>{item}</span>
            </li>
          ))}
        </ul>
        <div className="mt-10">
          <Link
            to="/"
            className="font-label-sm text-label-sm inline-flex items-center gap-2 rounded border border-outline-variant px-5 py-3 text-on-surface transition-colors hover:border-champagne hover:text-champagne-strong"
          >
            <Icon name="arrow_back" size={16} />
            {s.backHome}
          </Link>
        </div>
      </SectionShell>
    </div>
  )
}
