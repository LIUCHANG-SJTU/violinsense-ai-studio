import { useState } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { useI18n } from '../i18n'
import { Icon } from './Icon'
import { LanguageToggle } from './LanguageToggle'

export function TopNav() {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()

  const linkBase =
    'font-label-sm text-label-sm relative rounded px-3 py-2 transition-colors duration-300'
  const linkClass = ({ isActive }: { isActive: boolean }) =>
    isActive
      ? `${linkBase} text-primary font-bold after:absolute after:bottom-0 after:left-1/2 after:h-0.5 after:w-5 after:-translate-x-1/2 after:rounded-full after:bg-primary`
      : `${linkBase} text-on-surface-variant hover:bg-white/5 hover:text-primary`

  const items = [
    { to: '/', label: t.nav.home, end: true },
    { to: '/gallery', label: t.nav.gallery, end: false },
    { to: '/studio', label: t.nav.studio, end: false },
    { to: '/story', label: t.nav.story, end: false },
  ]

  return (
    <header className="fixed top-0 z-50 w-full border-b border-white/5 bg-graphite-surface/80 backdrop-blur-xl">
      <div className="mx-auto flex h-20 max-w-page items-center justify-between px-4 md:px-8">
        <Link
          to="/"
          className="font-headline-md text-headline-md font-bold tracking-tight text-primary"
        >
          {t.brand}
        </Link>

        <nav className="hidden items-center gap-1 md:flex">
          {items.map((it) => (
            <NavLink key={it.to} to={it.to} end={it.end} className={linkClass}>
              {it.label}
            </NavLink>
          ))}
        </nav>

        <div className="hidden items-center gap-3 md:flex">
          <LanguageToggle />
          <span className="font-label-sm text-label-sm inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-surface-container-high px-3 py-1.5 text-on-surface-variant">
            <Icon name="developer_mode" size={14} />
            {t.nav.localDemo}
          </span>
          <button
            type="button"
            onClick={() => navigate('/upload')}
            className="btn-primary-glow font-label-sm text-label-sm rounded border border-pitch-curve/50 bg-pitch-curve/10 px-4 py-2 text-pitch-curve transition-all"
          >
            {t.nav.startAnalysis}
          </button>
        </div>

        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-label={open ? t.nav.closeMenu : t.nav.openMenu}
          className="flex h-10 w-10 items-center justify-center rounded text-on-surface-variant hover:text-primary md:hidden"
        >
          <Icon name={open ? 'close' : 'menu'} />
        </button>
      </div>

      {open && (
        <div className="border-t border-white/5 bg-graphite-surface/95 px-4 py-4 backdrop-blur-xl md:hidden">
          <nav className="flex flex-col gap-1">
            {items.map((it) => (
              <NavLink
                key={it.to}
                to={it.to}
                end={it.end}
                onClick={() => setOpen(false)}
                className={({ isActive }) =>
                  `font-body-md text-body-md rounded px-3 py-3 transition-colors ${
                    isActive
                      ? 'bg-primary-container/10 text-primary'
                      : 'text-on-surface-variant hover:bg-white/5 hover:text-primary'
                  }`
                }
              >
                {it.label}
              </NavLink>
            ))}
          </nav>
          <div className="mt-4 flex items-center justify-between border-t border-white/5 pt-4">
            <LanguageToggle />
            <span className="font-label-sm text-label-sm inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-surface-container-high px-3 py-1.5 text-on-surface-variant">
              <Icon name="developer_mode" size={14} />
              {t.nav.localDemo}
            </span>
            <button
              type="button"
              onClick={() => {
                setOpen(false)
                navigate('/upload')
              }}
              className="font-label-sm text-label-sm rounded border border-pitch-curve/50 bg-pitch-curve/10 px-4 py-2 text-pitch-curve"
            >
              {t.nav.startAnalysis}
            </button>
          </div>
        </div>
      )}
    </header>
  )
}
