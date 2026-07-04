import { useI18n } from '../i18n'

export function Footer() {
  const { t } = useI18n()
  const links = [t.footer.physics, t.footer.aiMethod, t.footer.privacy, t.footer.contact]
  return (
    <footer className="mt-auto w-full border-t border-white/10 bg-background px-4 py-12 md:px-8">
      <div className="mx-auto flex max-w-page flex-col items-center justify-between gap-6 md:flex-row">
        <div className="text-center md:text-left">
          <div className="font-headline-lg text-headline-lg text-primary">{t.brand}</div>
          <div className="font-data-mono text-data-mono mt-1 text-silver-meta">{t.footer.tagline}</div>
        </div>
        <div className="flex flex-wrap justify-center gap-6">
          {links.map((label) => (
            <a
              key={label}
              href="#"
              className="font-label-sm text-label-sm text-on-surface-variant transition-colors hover:text-amber-glow"
            >
              {label}
            </a>
          ))}
        </div>
        <div className="font-body-md text-body-md text-center text-silver-meta md:text-right">
          {t.footer.copyright}
        </div>
      </div>
    </footer>
  )
}
