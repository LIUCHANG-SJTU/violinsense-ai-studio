import { useI18n } from '../i18n'

/** EN / 中文 switch. Persists via the i18n provider (localStorage). */
export function LanguageToggle({ className = '' }: { className?: string }) {
  const { lang, toggle } = useI18n()
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label="Toggle language"
      className={`font-label-sm text-label-sm flex items-center gap-1.5 rounded-md border border-white/10 px-2.5 py-1.5 text-on-surface-variant transition-colors hover:border-pitch-curve/40 hover:text-primary ${className}`}
    >
      <span className={lang === 'en' ? 'font-bold text-primary' : ''}>EN</span>
      <span className="text-white/20">/</span>
      <span className={lang === 'zh' ? 'font-bold text-primary' : ''}>中文</span>
    </button>
  )
}
