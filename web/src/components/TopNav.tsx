import { Link, NavLink } from 'react-router-dom'
import { useI18n } from '../i18n'
import { useTheme } from '../lib/theme'
import { Icon } from './Icon'
import { LanguageToggle } from './LanguageToggle'

/**
 * TopNav — V1.0 设计语言换装 (DESIGN.md §5/§6/§7)。
 * TopNav — V1.0 design-language restyle.
 *
 * 范围 (Scope): 纯视觉重写 — 仪器面板语域顶栏: 实底画布(禁玻璃拟态 backdrop-blur)、
 *   发丝线分隔、品牌字标走丝印语法、一级导航走 vs-segment 方键语法(选中 = 抬起层 +
 *   顶部 2px teal 线)、右侧工具为方形描边按键、唯一实心 teal CTA。
 *   全部路由/处理器/aria 标注零改动。
 * Scope: visual rewrite only — instrument-panel top bar: solid canvas (no glass),
 *   hairlines, silkscreen wordmark, primary nav as vs-segment keys (active =
 *   elevated + 2px teal top line), right tools as square outlined keys, single
 *   solid teal CTA. All routes/handlers/aria attributes unchanged.
 * 规范: web/design/DESIGN.md §2.4(唯一主操作)/§4.2(圆角)/§5(vs-segment/vs-status-dot)/§7(动效 80ms)。
 * Spec: web/design/DESIGN.md.
 */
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

  // 方形描边工具键 (Leica 方角按键语法): 32px 键位, 发丝线描边, 悬停只换边线与字色
  // Square outlined tool keys: 32px, hairline border, hover swaps border/text only
  const toolKey =
    'inline-flex h-8 w-8 items-center justify-center rounded-md border border-outline-variant/60 text-on-surface-variant transition-colors hover:border-teal hover:text-on-surface'

  return (
    <header className="sticky top-0 z-40 h-14 border-b border-outline-variant/45 bg-graphite-deep">
      {/* <sm 收紧水平内距: 390px 抽验实证 19px 残余溢出(R6.4 E 线) */}
      {/* Tighter horizontal padding below sm: kills the residual 19px 390px
          overflow found by the R6.4 mobile spot-check. */}
      <div className="flex h-full items-center justify-between px-2 sm:px-4 lg:px-5">
        {/* Left: Brand + Sidebar Collapse */}
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={onToggleSidebar}
            className={toolKey + ' lg:hidden'}
            aria-label="Toggle workspace menu"
          >
            <Icon name="menu" className="text-[19px]" />
          </button>
          <button
            type="button"
            onClick={onToggleCollapse}
            className="hidden h-8 w-8 items-center justify-center rounded-md text-silver-meta transition-colors hover:bg-graphite-elevated hover:text-on-surface lg:inline-flex"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            <Icon name={sidebarCollapsed ? 'left_panel_open' : 'left_panel_close'} className="text-[19px]" />
          </button>
          {/* 字标: 方形刻字格 + 无衬线字标 — 金只落在「AI」题字一处 (每屏一处主体) */}
          {/* Wordmark: square engraved tile + sans wordmark; gold lands only on the AI accent */}
          <Link to="/" className="flex items-center gap-2.5 whitespace-nowrap">
            <span className="flex h-7 w-7 items-center justify-center rounded-md border border-outline-variant/60 text-primary">
              <Icon name="graphic_eq" className="text-[17px]" />
            </span>
            <span className="text-[15px] font-semibold uppercase tracking-[0.08em] text-on-surface">
              ViolinSense&nbsp;<span className="text-champagne">AI</span>
            </span>
          </Link>
        </div>

        {/* Center: 5 concise top-level destinations — vs-segment 方键语法 */}
        {/* Center: 5 destinations as segment keys (active = elevated + 2px teal top line) */}
        <nav className="hidden items-stretch md:flex" aria-label="Primary navigation">
          {links.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `whitespace-nowrap px-3 py-1 text-[13px] font-medium transition-colors ${
                  isActive
                    ? 'bg-graphite-elevated text-on-surface shadow-[inset_0_2px_0_0_var(--vs-teal-strong)]'
                    : 'text-on-surface-variant hover:text-on-surface'
                }`
              }
            >
              <span className="inline-block py-1.5">{item.label}</span>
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
            className={toolKey}
          >
            <Icon name={themeIcon} className="text-[18px]" />
          </button>
          <LanguageToggle />
          <Link
            to="/upload"
            className="btn-primary whitespace-nowrap px-3 py-1.5 text-xs"
          >
            <Icon name="mic" className="text-[15px]" />
            {/* <sm 只留图标: 390px 移动端 TopNav 不再横向溢出(R6.4 抽验实证 80px) */}
            {/* Icon-only below sm: kills the 390px TopNav overflow (R6.4 spot-check) */}
            <span className="hidden sm:inline">{lang === 'zh' ? '录制 / 分析' : 'Analyze'}</span>
          </Link>
        </div>
      </div>
    </header>
  )
}
