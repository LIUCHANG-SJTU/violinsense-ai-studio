import { Link, NavLink } from 'react-router-dom'
import { useI18n } from '../i18n'
import { useTheme } from '../lib/theme'
import { Icon } from './Icon'
import { LanguageToggle } from './LanguageToggle'

interface TopNavProps {
  onToggleSidebar: () => void
  sidebarCollapsed: boolean
  onToggleCollapse: () => void
}

export function TopNav({ onToggleSidebar, sidebarCollapsed, onToggleCollapse }: TopNavProps) {
  const { lang } = useI18n()
  const { preference, cycleTheme } = useTheme()

  const links = [
    { to: '/practice', label: lang === 'zh' ? '练习室' : 'Practice' },
    { to: '/scores', label: lang === 'zh' ? '琴谱' : 'Scores' },
    { to: '/studio', label: lang === 'zh' ? '创作' : 'Studio' },
    { to: '/ensemble', label: lang === 'zh' ? '合奏' : 'Ensemble' },
    { to: '/exams', label: lang === 'zh' ? '考级' : 'Exams' },
  ]

  const themeIcon =
    preference === 'dark' ? 'dark_mode' : preference === 'light' ? 'light_mode' : 'contrast'

  return (
    <header className="sticky top-0 z-40 h-14 border-b border-outline-variant/50 bg-graphite-deep/95 backdrop-blur-md">
      <div className="flex h-full items-center justify-between px-4 lg:px-5">
        {/* Left: Brand + Sidebar Collapse */}
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={onToggleSidebar}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-outline-variant/60 text-on-surface-variant hover:text-on-surface lg:hidden"
            aria-label="Toggle workspace menu"
          >
            <Icon name="menu" className="text-[19px]" />
          </button>
          <button
            type="button"
            onClick={onToggleCollapse}
            className="hidden h-8 w-8 items-center justify-center rounded-md text-silver-meta transition-colors hover:bg-surface-elevated hover:text-on-surface lg:inline-flex"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            <Icon name={sidebarCollapsed ? 'left_panel_open' : 'left_panel_close'} className="text-[19px]" />
          </button>
          <Link to="/" className="flex items-center gap-2.5 whitespace-nowrap">
            <span className="flex h-7 w-7 items-center justify-center rounded-md border border-primary/40 bg-primary/15 text-primary">
              <Icon name="graphic_eq" className="text-[17px]" />
            </span>
            <span className="font-headline-md text-[17px] font-semibold tracking-tight text-on-surface">
              ViolinSense <span className="text-primary">AI</span>
            </span>
          </Link>
        </div>

        {/* Center: 5 concise top-level destinations */}
        <nav className="hidden items-center gap-1 md:flex" aria-label="Primary navigation">
          {links.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-primary/15 text-primary'
                    : 'text-on-surface-variant hover:text-on-surface'
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>

        {/* Right: Theme + Language + Single Primary CTA */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={cycleTheme}
            aria-label="Switch theme"
            title={`Theme: ${preference} (click to cycle dark / light / system)`}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-outline-variant/60 text-on-surface-variant transition-colors hover:text-primary"
          >
            <Icon name={themeIcon} className="text-[18px]" />
          </button>
          <LanguageToggle />
          <Link
            to="/upload"
            className="btn-primary whitespace-nowrap px-3 py-1.5 text-xs"
          >
            <Icon name="mic" className="text-[15px]" />
            <span>{lang === 'zh' ? '录制 / 分析' : 'Analyze'}</span>
          </Link>
        </div>
      </div>
    </header>
  )
}
