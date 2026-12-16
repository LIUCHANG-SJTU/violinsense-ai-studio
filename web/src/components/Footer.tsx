import { useI18n } from '../i18n'

/**
 * Footer — V1.0 设计语言换装 (DESIGN.md §5/§6)。
 * Footer — V1.0 design-language restyle.
 *
 * 范围 (Scope): 纯视觉重写 — 双场景共享的收尾条: 发丝线上缘 + 小字号列
 *   (footer.design 研读落点: typographic/small-type 结构, 非大字营销脚注)。
 *   字标走 sans 丝印语法(不加衬线展示字 — 本条同时出现在工作站页),
 *   meta 行 mono; 链接与文案零改动。
 * Scope: visual rewrite only — shared closing strip: hairline top + small-type row.
 *   Sans silkscreen wordmark (no serif display — this strip also renders on
 *   workstation pages); mono meta line. Links and copy unchanged.
 * 规范: web/design/DESIGN.md §3.3(字阶)/§6(双场景混用检查)。
 * Spec: web/design/DESIGN.md.
 */
export function Footer() {
  const { t } = useI18n()
  const links = [t.footer.physics, t.footer.aiMethod, t.footer.privacy, t.footer.contact]
  return (
    <footer className="mt-auto w-full border-t border-outline-variant/45 bg-graphite-deep px-4 py-10 md:px-8">
      <div className="mx-auto flex max-w-page flex-col items-center justify-between gap-6 md:flex-row">
        <div className="text-center md:text-left">
          <div className="text-[13px] font-semibold uppercase tracking-[0.08em] text-on-surface">
            ViolinSense <span className="text-champagne">AI</span>
          </div>
          <div className="tabular-metrics mt-1 text-[11px] text-silver-meta">{t.footer.tagline}</div>
        </div>
        <div className="flex flex-wrap justify-center gap-x-6 gap-y-2">
          {links.map((label) => (
            <a
              key={label}
              href="#"
              className="text-[11px] font-medium text-on-surface-variant transition-colors hover:text-on-surface"
            >
              {label}
            </a>
          ))}
        </div>
        <div className="tabular-metrics text-center text-[11px] text-silver-meta md:text-right">
          {t.footer.copyright}
        </div>
      </div>
    </footer>
  )
}
