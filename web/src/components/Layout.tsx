import { useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { useI18n } from '../i18n'
import { useStudio } from '../lib/studioStore'
import { Footer } from './Footer'
import { GlobalPlayerBar } from './GlobalPlayerBar'
import { Icon } from './Icon'
import { ScrollToTop } from './ScrollToTop'
import { TopNav } from './TopNav'

/**
 * Layout — V1.0 设计语言换装 (DESIGN.md §5/§6)。
 * Layout — V1.0 design-language restyle.
 *
 * 范围 (Scope): 纯视觉重写 — 工作站语域外壳: 轨道灰侧栏(vs-eyebrow 分组 + 发丝线行)、
 *   选中行 = 抬起层 + 左缘 2px teal 线、运行模式卡 = vs-panel + vs-status-dot + mono 版本号。
 *   导航数据(SIDEBAR_SECTIONS)/路由/处理器/折叠逻辑零改动; 数据接线零改动。
 * Scope: visual rewrite only — workstation shell: rail sidebar (vs-eyebrow groups +
 *   hairline rows), active row = elevated + 2px teal left line, runtime-mode card as
 *   vs-panel with vs-status-dot + mono version. Nav data, routes, handlers and
 *   collapse logic unchanged; data wiring unchanged.
 * 规范: web/design/DESIGN.md §2.5(状态点语法)/§4.1(行高三档)/§5(vs-panel/vs-eyebrow/vs-hairline-row)。
 * Spec: web/design/DESIGN.md.
 */
interface NavSection {
  titleEn: string
  titleZh: string
  items: Array<{ to: string; icon: string; en: string; zh: string; end?: boolean }>
}

const SIDEBAR_SECTIONS: NavSection[] = [
  {
    titleEn: 'Studio',
    titleZh: '工作台',
    items: [
      { to: '/', icon: 'home', en: 'Home Studio', zh: '个人工作室', end: true },
      { to: '/practice', icon: 'tune', en: 'Practice Labs', zh: '多乐器练习室' },
      { to: '/scores', icon: 'library_music', en: 'MusicIR Scores', zh: '智能琴谱工坊' },
      { to: '/studio', icon: 'auto_awesome', en: 'Music Creation', zh: '音乐创作工作台' },
      { to: '/ensemble', icon: 'groups', en: 'Adaptive Ensemble', zh: '实时自适应合奏' },
    ],
  },
  {
    titleEn: 'Academy & Audio',
    titleZh: '考级与音频',
    items: [
      { to: '/exams', icon: 'school', en: 'Exam Academy', zh: '全球考级学院' },
      { to: '/maestro', icon: 'psychology', en: 'AI Maestro', zh: 'AI 证据导师' },
      { to: '/diagnostics', icon: 'monitor_heart', en: 'Motion & Doctor', zh: '姿态与乐器体检' },
      { to: '/motion', icon: 'accessibility_new', en: 'Motion Studio', zh: '姿态分析' },
      { to: '/gallery', icon: 'graphic_eq', en: 'Sample Gallery', zh: '参考样本库' },
      { to: '/upload', icon: 'upload_file', en: 'Upload & Analyze', zh: '录音与上传分析' },
    ],
  },
  {
    titleEn: 'Research & System',
    titleZh: '科研与部署',
    items: [
      { to: '/research', icon: 'science', en: 'Research & Bench', zh: '科研实验台' },
      { to: '/models', icon: 'dns', en: 'Model Hub', zh: '模型中心与设置' },
      { to: '/story', icon: 'menu_book', en: 'Architecture', zh: '架构说明' },
    ],
  },
]

export function Layout() {
  const { lang } = useI18n()
  const { runtimeMode, backendHealth, tracks } = useStudio()
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(false)

  const modeLabel =
    runtimeMode === 'optional_cloud'
      ? lang === 'zh'
        ? '可选云端模型模式'
        : 'Optional Cloud Mode'
      : runtimeMode === 'self_hosted'
        ? lang === 'zh'
          ? `自托管后端 v${backendHealth?.version ?? '0.4'}`
          : `Self-Hosted v${backendHealth?.version ?? '0.4'}`
        : lang === 'zh'
          ? '浏览器本地模式'
          : 'Browser Local Mode'

  const renderNav = (compact: boolean, onNavigate?: () => void) => (
    <div className="flex h-full flex-col justify-between py-4">
      <div className="px-2.5">
        {SIDEBAR_SECTIONS.map((sec, si) => (
          <div key={sec.titleEn} className={si > 0 ? 'mt-5 border-t border-outline-variant/40 pt-4' : ''}>
            {!compact && (
              <div className="vs-eyebrow mb-1.5 px-2.5">
                {lang === 'zh' ? sec.titleZh : sec.titleEn}
              </div>
            )}
            <div>
              {sec.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  onClick={onNavigate}
                  title={compact ? (lang === 'zh' ? item.zh : item.en) : undefined}
                  className={({ isActive }) =>
                    `flex items-center ${compact ? 'justify-center px-2' : 'gap-2.5 px-2.5'} py-2 text-[13px] font-medium transition-colors ${
                      isActive
                        ? 'bg-graphite-elevated text-on-surface shadow-[inset_2px_0_0_0_var(--vs-teal-strong)]'
                        : 'text-on-surface-variant hover:text-on-surface'
                    }`
                  }
                >
                  <Icon name={item.icon} className="text-[18px] shrink-0" />
                  {!compact && <span className="truncate">{lang === 'zh' ? item.zh : item.en}</span>}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </div>

      {!compact && (
        // 运行模式卡: 丝印面板头 + 状态点 + mono 版本 (Vercel ● Ready 语法)
        // Runtime-mode card: panel head + status dot + mono version
        <div className="vs-panel mx-3 mt-6 text-xs">
          <div className="vs-panel-head">
            <span>{lang === 'zh' ? '运行模式 · Runtime' : 'Runtime'}</span>
            <span className="tabular-metrics text-[10px] text-silver-meta">
              {runtimeMode === 'self_hosted' ? `v${backendHealth?.version ?? '0.4'}` : 'local'}
            </span>
          </div>
          <div className="px-3 py-2.5">
            <div className="flex items-center gap-2 font-medium text-on-surface">
              <span className="vs-status-dot" />
              {modeLabel}
            </div>
            <p className="mt-1.5 text-[11px] leading-relaxed text-silver-meta">
              {runtimeMode === 'browser_local'
                ? lang === 'zh'
                  ? '零密钥运行 · IndexedDB 持久化与本地 DSP 引擎已启用。'
                  : 'Zero-key startup · IndexedDB & local DSP engines active.'
                : lang === 'zh'
                  ? '已连接自托管 FastAPI 与任务队列。'
                  : 'Connected to self-hosted FastAPI & job gateway.'}
            </p>
          </div>
        </div>
      )}
    </div>
  )

  return (
    <div className="flex min-h-screen flex-col bg-graphite-deep text-on-surface">
      <ScrollToTop />
      <TopNav
        onToggleSidebar={() => setDrawerOpen((v) => !v)}
        sidebarCollapsed={collapsed}
        onToggleCollapse={() => setCollapsed((c) => !c)}
      />

      <div className="flex flex-1">
        {/* Desktop collapsible workspace rail */}
        <aside
          className={`hidden shrink-0 border-r border-outline-variant/45 bg-graphite-deep transition-all lg:block ${
            collapsed ? 'w-16' : 'w-56'
          }`}
        >
          <div className="sticky top-14 h-[calc(100vh-3.5rem)] overflow-y-auto">
            {renderNav(collapsed)}
          </div>
        </aside>

        {/* Mobile slide-over drawer */}
        {drawerOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <div
              className="fixed inset-0 bg-black/60"
              onClick={() => setDrawerOpen(false)}
              aria-hidden="true"
            />
            <aside className="relative z-10 h-full w-64 overflow-y-auto border-r border-outline-variant/60 bg-graphite-deep">
              <div className="flex h-14 items-center justify-between border-b border-outline-variant/45 px-4">
                <span className="text-[15px] font-semibold uppercase tracking-[0.08em] text-on-surface">
                  ViolinSense <span className="text-champagne">AI</span>
                </span>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(false)}
                  className="rounded p-1 text-silver-meta hover:text-on-surface"
                  aria-label="Close navigation"
                >
                  <Icon name="close" className="text-[20px]" />
                </button>
              </div>
              {renderNav(false, () => setDrawerOpen(false))}
            </aside>
          </div>
        )}

        {/* Main workspace canvas (extra bottom padding when global player is visible) */}
        <div className={`flex min-w-0 flex-1 flex-col ${tracks.length > 0 ? 'pb-20' : ''}`}>
          <main className="mx-auto w-full max-w-[1360px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
            <Outlet />
          </main>
          <Footer />
        </div>
      </div>

      <GlobalPlayerBar />
    </div>
  )
}
