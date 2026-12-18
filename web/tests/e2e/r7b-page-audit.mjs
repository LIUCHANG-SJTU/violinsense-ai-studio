/**
 * R7.0 B 线 — 12 页面交互审计(playwright, 真实后端)。
 *
 * 审计矩阵: 12 页 × 5 检查项:
 *   1. load_no_pageerror      页面加载与 1.5s 静置期零 pageerror
 *   2. nav_reachable          路由可达: 侧栏/顶部主出现或首页卡片链接指向本路由
 *   3. theme_toggle_no_crash  深浅主题循环切换 2 次, 根类切换生效, 零 pageerror
 *   4. mobile_390_no_crash    390x844 视口加载, 零 pageerror, 横向溢出 ≤12px
 *   5. interactive_elements   可交互元素(启用态 button/input/textarea/select)≥2
 *
 * 模式区分检查(任务 4): 同一 dist(VITE_API_BASE_URL='')双通行:
 *   A 通: localStorage 注入后端地址 → 布局应显示 Self-Hosted 模式,
 *         /studio-music 能力横幅非 local 态(真实探测后端)。
 *   B 通: 清空 localStorage(浏览器本地模式)→ 布局应显示 Browser Local Mode,
 *         /studio-music 必须出现 ms-banner-local 且提交按钮禁用 — 不虚报
 *         后端能力(probeBackendHealth('') → null 降级链)。
 *
 * 输出: AUDIT_OUT 目录 r7b_page_audit.json + 控制台矩阵; 文档由 sbatch 侧
 * 汇总写入 docs/r7b_page_audit.md。
 * EN: R7.0 line-B 12-page interaction audit + backend/local mode honesty check.
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

const BASE = (process.env.E2E_BASE ?? 'http://127.0.0.1:8925').replace(/\/$/, '')
const EXEC = process.env.CHROMIUM_PATH
const OUT = process.env.AUDIT_OUT ?? '/tmp/r7b_audit'
fs.mkdirSync(OUT, { recursive: true })

const PAGES = [
  { key: 'home', route: '/', name: 'Home' },
  { key: 'performance', route: '/performance', name: 'Performance Practice' },
  { key: 'score-studio', route: '/scores', name: 'Smart Score Studio' },
  { key: 'ensemble', route: '/ensemble', name: 'Adaptive Ensemble' },
  { key: 'music-studio', route: '/studio-music', name: 'AI Music Studio' },
  { key: 'maestro', route: '/maestro', name: 'AI Maestro' },
  { key: 'motion', route: '/motion', name: 'Motion Studio' },
  { key: 'exam', route: '/exam', name: 'Exam Academy' },
  { key: 'instrument-doctor', route: '/instrument-doctor', name: 'Instrument Doctor' },
  { key: 'audio-tools', route: '/instrument-doctor', name: 'Audio Tools (InstrumentDoctor panel)' },
  { key: 'workspace', route: '/workspace', name: 'Music Workspace' },
  { key: 'research', route: '/research', name: 'Research Lab' },
]

const CHECKS = ['load_no_pageerror', 'nav_reachable', 'theme_toggle_no_crash',
                'mobile_390_no_crash', 'interactive_elements']

const matrix = {}   // key -> {name, route, checks:{c:{pass, detail}}}

assert.ok(EXEC, 'CHROMIUM_PATH env required')
const browser = await chromium.launch({
  executablePath: EXEC,
  args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox',
         '--use-gl=swiftshader', '--enable-unsafe-swiftshader'],
})

/* ---------- A 通: 后端连接模式(真实 loopback 后端) ---------- */
{
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } })
  const page = await ctx.newPage()
  const pageErrors = []
  page.on('pageerror', (e) => { if (pageErrors.length < 40) pageErrors.push(String(e)) })
  // 注入后端地址(R6 语义: localStorage > VITE_API_BASE_URL)
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' })
  await page.evaluate((b) => localStorage.setItem('violinsense_api_base', b), BASE)

  // 首页链接清单(nav 可达性证据)
  await page.goto(`${BASE}/`, { waitUntil: 'load', timeout: 30000 })
  await page.waitForTimeout(1500)
  const homeLinks = await page.evaluate(() =>
    Array.from(document.querySelectorAll('a')).map((a) => a.getAttribute('href') ?? ''))

  for (const p of PAGES) {
    const row = { name: p.name, route: p.route, checks: {} }
    matrix[p.key] = row
    const errs = () => pageErrors.length

    // 1) load
    let delta0 = errs()
    let loadOk = true
    let loadDetail = ''
    try {
      await page.goto(`${BASE}${p.route}`, { waitUntil: 'load', timeout: 30000 })
      await page.waitForTimeout(1500)
    } catch (e) {
      loadOk = false
      loadDetail = String(e).slice(0, 140)
    }
    const loadErrs = pageErrors.slice(delta0)
    row.checks.load_no_pageerror = {
      pass: loadOk && loadErrs.length === 0,
      detail: loadDetail || (loadErrs.length ? `pageerror: ${loadErrs[0].slice(0, 140)}` : 'clean load'),
    }

    // 2) nav reachable(侧栏/首页链接存在 + 主导航组件渲染)
    const navInfo = await page.evaluate((route) => {
      const links = Array.from(document.querySelectorAll('a')).map((a) => a.getAttribute('href') ?? '')
      const primaryNav = !!document.querySelector('nav[aria-label="Primary navigation"]')
      const sidebarLinks = links.filter((h) => h && h.startsWith('/'))
      return { primaryNav, hasRoute: sidebarLinks.includes(route), nLinks: sidebarLinks.length }
    }, p.route).catch(() => ({ primaryNav: false, hasRoute: false, nLinks: 0 }))
    const linkedEverywhere = navInfo.hasRoute || homeLinks.includes(p.route) || p.route === '/'
    row.checks.nav_reachable = {
      pass: !!navInfo.primaryNav && linkedEverywhere,
      detail: `primaryNav=${navInfo.primaryNav} sidebar/home_link=${linkedEverywhere}`,
    }

    // 3) theme toggle
    delta0 = errs()
    let themeDetail = ''
    let themeOk = true
    try {
      const before = await page.evaluate(() => ({
        cls: document.documentElement.className,
        title: document.querySelector('[aria-label="Switch theme"]')?.getAttribute('title') ?? '',
      }))
      const themeBtn = page.locator('[aria-label="Switch theme"]')
      await themeBtn.click({ timeout: 5000 })
      await page.waitForTimeout(300)
      await themeBtn.click({ timeout: 5000 })
      await page.waitForTimeout(300)
      const after = await page.evaluate(() => ({
        cls: document.documentElement.className,
        title: document.querySelector('[aria-label="Switch theme"]')?.getAttribute('title') ?? '',
      }))
      const resolved = await page.evaluate(() =>
        document.documentElement.classList.contains('dark') ||
        document.documentElement.classList.contains('light'))
      themeOk = resolved && (before.cls !== after.cls || before.title !== after.title)
      themeDetail = `root="${after.cls.slice(0, 40)}" pref="${after.title.slice(0, 40)}"`
    } catch (e) {
      themeOk = false
      themeDetail = String(e).slice(0, 140)
    }
    const themeErrs = pageErrors.slice(delta0)
    row.checks.theme_toggle_no_crash = {
      pass: themeOk && themeErrs.length === 0,
      detail: themeDetail + (themeErrs.length ? ` pageerror:${themeErrs[0].slice(0, 100)}` : ''),
    }

    // 5) interactive elements(先在桌面视口统计)
    const nInteractive = await page.evaluate(() =>
      Array.from(document.querySelectorAll('button, input, textarea, select'))
        .filter((el) => !el.hasAttribute('disabled') && el.offsetParent !== null).length)
      .catch(() => 0)
    row.checks.interactive_elements = {
      pass: nInteractive >= 2,
      detail: `enabled_controls=${nInteractive}`,
    }

    // 4) mobile 390x844(放在最后, 完成后恢复视口)
    delta0 = errs()
    let mobOk = true
    let mobDetail = ''
    try {
      await page.setViewportSize({ width: 390, height: 844 })
      await page.goto(`${BASE}${p.route}`, { waitUntil: 'load', timeout: 30000 })
      await page.waitForTimeout(1200)
      const overflow = await page.evaluate(() =>
        Math.max(document.documentElement.scrollWidth - document.documentElement.clientWidth, 0))
      const mobErrs = pageErrors.slice(delta0)
      mobOk = overflow <= 12 && mobErrs.length === 0
      mobDetail = `h_overflow=${overflow}px pageErrors=${mobErrs.length}`
    } catch (e) {
      mobOk = false
      mobDetail = String(e).slice(0, 140)
    }
    row.checks.mobile_390_no_crash = { pass: mobOk, detail: mobDetail }
    await page.setViewportSize({ width: 1280, height: 900 })
    console.log(`AUDIT ${p.key.padEnd(18)} ${Object.values(row.checks).every((c) => c.pass) ? 'ALLPASS' : 'SOMEFAIL'}`)
  }

  // 模式 A 证据: 自托管模式标签 + studio-music 非 local 横幅
  await page.goto(`${BASE}/studio-music`, { waitUntil: 'load' })
  await page.waitForTimeout(1500)
  const modeA = await page.evaluate(() => document.body.innerText.includes('Self-Hosted') || document.body.innerText.includes('自托管'))
  const localBannerA = await page.locator('[data-testid="ms-banner-local"]').count()
  fs.writeFileSync(path.join(OUT, 'mode_connected.json'), JSON.stringify({
    self_hosted_label: modeA, local_banner_shown: localBannerA > 0, home_links: homeLinks,
  }, null, 1))
  await ctx.close()
}

/* ---------- B 通: 浏览器本地模式(VITE_API_BASE_URL='', localStorage 清空) ---------- */
{
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } })
  const page = await ctx.newPage()
  const pageErrors = []
  page.on('pageerror', (e) => { if (pageErrors.length < 40) pageErrors.push(String(e)) })
  await page.goto(`${BASE}/`, { waitUntil: 'load' })
  await page.evaluate(() => localStorage.removeItem('violinsense_api_base'))
  const localRow = {}
  for (const p of PAGES) {
    await page.goto(`${BASE}${p.route}`, { waitUntil: 'load', timeout: 30000 })
    await page.waitForTimeout(1200)
    const t = await page.evaluate(() => document.body.innerText)
    // 不虚报: 本地模式下不得出现"就绪/connected/ready"类后端能力断言
    const falseClaims = /\bACE-Step GPU ready\b|后端已连接|Backend connected|GPU 就绪/.test(t)
    localRow[p.key] = {
      browser_local_label: /Browser Local Mode|浏览器本地模式/.test(t),
      false_capability_claims: falseClaims,
      pageErrors: pageErrors.length,
    }
  }
  await page.goto(`${BASE}/studio-music`, { waitUntil: 'load' })
  await page.waitForTimeout(1500)
  const localBanner = await page.locator('[data-testid="ms-banner-local"]').count()
  const submitDisabled = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="ms-submit"]')
    return el ? el.disabled || el.getAttribute('aria-disabled') === 'true' : null
  })
  fs.writeFileSync(path.join(OUT, 'mode_local.json'), JSON.stringify({
    per_page: localRow, studio_music: { ms_banner_local: localBanner > 0, submit_disabled: submitDisabled },
  }, null, 1))
  await ctx.close()
}

await browser.close()

fs.writeFileSync(path.join(OUT, 'r7b_page_audit.json'), JSON.stringify({ base: BASE, checks: CHECKS, pages: matrix }, null, 1))
let total = 0, pass = 0
for (const p of PAGES) {
  const row = matrix[p.key]
  for (const c of CHECKS) {
    total++
    if (row.checks[c]?.pass) pass++
    console.log(`MATRIX ${p.key.padEnd(18)} ${c.padEnd(22)} ${row.checks[c]?.pass ? 'PASS' : 'FAIL'} ${row.checks[c]?.detail ?? ''}`.slice(0, 180))
  }
}
console.log(`AUDIT_SUMMARY ${pass}/${total}`)
process.exit(pass === total ? 0 : 1)
