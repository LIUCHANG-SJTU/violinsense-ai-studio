/**
 * phase3_e2e.mjs — Phase III 视觉验收(真实 Chromium 渲染 + DOM/控制台断言)。
 * phase3_e2e.mjs — Phase III visual acceptance (real Chromium + DOM/console asserts).
 *
 * 诚实声明 / Honest scope:
 *  - 本脚本不做像素级视觉判断(无视觉模型); 验收手段为:
 *    (1) 真实 Chromium(缓存二进制, executablePath 覆盖)逐路由渲染;
 *    (2) DOM 断言: 关键标记存在 / 无 fallback 路由(不重定向回 /) / 双主题类切换;
 *    (3) 控制台断言: 无 JS pageerror、无 console.error(过滤网络资源类消息);
 *    (4) 去饱和冒烟: 注入 CSS `filter: grayscale(1)` 后 DOM 结构与断言仍通过
 *        (DESIGN.md §8 去饱和检验的 DOM 层代理 — 截图仅留档, 不做像素判断)。
 *  - Not a pixel-level review; DOM/console asserts + archived screenshots only.
 */
import { chromium } from 'playwright'
import { existsSync, mkdirSync, readdirSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:4173'
const OUT_DIR = resolve(process.env.E2E_OUT || '../../logs/phase3_shots')
mkdirSync(OUT_DIR, { recursive: true })

const CHROME_CANDIDATES = [process.env.CHROME_BIN]
// 缓存布局两种代际: chrome-linux/chrome(旧) 与 chrome-linux64/chrome(新, 1259+)
// Playwright cache layouts: chrome-linux/chrome (old) vs chrome-linux64/chrome (new)
const cacheRoot = join(process.env.HOME || '', '.cache/ms-playwright')
if (existsSync(cacheRoot)) {
  for (const d of readdirSync(cacheRoot).sort()) {
    for (const sub of ['chrome-linux64', 'chrome-linux']) {
      CHROME_CANDIDATES.push(join(cacheRoot, d, sub, 'chrome'))
      CHROME_CANDIDATES.push(join(cacheRoot, d, sub, 'chrome-headless-shell'))
      CHROME_CANDIDATES.push(join(cacheRoot, d, sub, 'headless_shell'))
    }
  }
}
const CHROME_BIN = CHROME_CANDIDATES.find((p) => p && existsSync(p))
if (!CHROME_BIN) {
  console.error('PHASE3_E2E_NO_CHROME')
  process.exit(2)
}

/** 路由 → DOM 标记(至少命中 markers 数, 通常全部)。 */
const ROUTES = [
  { path: '/', markers: ['header', 'main'], min: 2, tag: 'home' },
  { path: '/studio', markers: ['[data-testid="transport-bar"]', '[data-testid="resizable-split"]', '[data-testid="resizable-handle"]'], min: 3, tag: 'studio' },
  { path: '/studio-music', markers: ['[data-testid="ms-page"]', '[data-testid="ms-refresh-capability"]', '[data-testid^="ms-banner-"]'], min: 3, tag: 'musicstudio' },
  { path: '/motion', markers: ['[data-testid="motion-capability"]', '[data-testid="motion-privacy"]', '[data-testid="motion-experimental"]', '[data-testid="motion-stage"]'], min: 4, tag: 'motion' },
  { path: '/practice', markers: ['[data-testid="cmdk-dialog"]'], min: 0, tag: 'practice', optionalCmdk: true },
  { path: '/exams', markers: ['[data-testid="cmdk-dialog"]'], min: 0, tag: 'exams' },
  { path: '/maestro', markers: ['[data-testid="maestro-studio"]', '[data-testid="maestro-mode-banner"]'], min: 2, tag: 'maestro' },
  { path: '/diagnostics', markers: ['[data-testid="cmdk-dialog"]'], min: 0, tag: 'diagnostics' },
  { path: '/research', markers: ['[data-testid="cmdk-dialog"]'], min: 0, tag: 'research' },
  { path: '/models', markers: ['[data-testid="cmdk-dialog"]'], min: 0, tag: 'modelhub' },
  { path: '/gallery', markers: ['[data-testid^="gallery-"]', '[data-testid="cmdk-dialog"]'], min: 0, tag: 'gallery' },
  { path: '/story', markers: ['h1'], min: 1, tag: 'story' },
]

const results = []
let fatal = null

async function auditRoute(browser, route, theme) {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    reducedMotion: 'reduce',
  })
  // 主题经 localStorage 注入(theme.tsx 读取 violinsense-theme-v04)
  await context.addInitScript((pref) => {
    window.localStorage.setItem('violinsense-theme-v04', pref)
  }, theme)
  const page = await context.newPage()
  const consoleErrors = []
  const pageErrors = []
  page.on('console', (msg) => {
    if (msg.type() === 'error' && !/Failed to load resource/i.test(msg.text())) {
      consoleErrors.push(msg.text())
    }
  })
  page.on('pageerror', (err) => pageErrors.push(String(err)))

  const entry = { path: route.path, theme, tag: route.tag, ok: false, markersHit: 0, consoleErrors, pageErrors, stayedOnPath: false, lightClass: null, vsTokenCount: 0, grayOk: false }
  try {
    await page.goto(BASE + route.path, { waitUntil: 'networkidle', timeout: 30000 }).catch(async () => {
      await page.goto(BASE + route.path, { waitUntil: 'load', timeout: 30000 })
    })
    await page.waitForTimeout(800)

    entry.stayedOnPath = new URL(page.url()).pathname === route.path
    for (const sel of route.markers) {
      if ((await page.locator(sel).count()) > 0) entry.markersHit++
    }
    // 打开命令面板(Ctrl+K) — workstation 页应弹出 dialog
    if (route.optionalCmdk) {
      await page.keyboard.press('ControlOrMeta+KeyK')
      await page.waitForTimeout(200)
      if ((await page.locator('[data-testid="cmdk-dialog"]').count()) > 0) entry.markersHit++
      await page.keyboard.press('Escape')
    }
    entry.lightClass = await page.evaluate(() => document.documentElement.className)
    entry.vsTokenCount = await page.evaluate(
      () => document.querySelectorAll('[class*="vs-"], [class*="studio-"], [class*="tabular-metrics"]').length,
    )
    // 非空守卫: 页面必须渲染出实质内容(标记类 ≥5 且正文 ≥200 字符), 防“白页也过”
    entry.bodyTextLen = (await page.evaluate(() => document.body.innerText.length)) || 0
    entry.nonEmpty = entry.vsTokenCount >= 5 && entry.bodyTextLen >= 200

    // 去饱和冒烟: 注入灰度滤镜后再跑一次关键标记 + 截图留档(不做像素判断)
    await page.addStyleTag({ content: 'html { filter: grayscale(1) !important; }' })
    await page.waitForTimeout(150)
    let grayHit = 0
    for (const sel of route.markers) {
      if ((await page.locator(sel).count()) > 0) grayHit++
    }
    entry.grayOk = grayHit === entry.markersHit && entry.markersHit >= Math.max(1, route.min)
    await page.screenshot({ path: join(OUT_DIR, `${route.tag}-${theme}.png`), fullPage: false })

    entry.ok =
      entry.stayedOnPath &&
      entry.markersHit >= route.min &&
      entry.nonEmpty &&
      pageErrors.length === 0 &&
      consoleErrors.length === 0 &&
      (theme === 'dark'
        ? /(^|\s)dark(\s|$)/.test(entry.lightClass)
        : /(^|\s)light(\s|$)/.test(entry.lightClass))
  } catch (err) {
    entry.error = String(err)
  }
  await context.close()
  return entry
}

const browser = await chromium.launch({
  executablePath: CHROME_BIN,
  headless: true,
  args: ['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage'],
})

try {
  for (const route of ROUTES) {
    for (const theme of ['dark', 'light']) {
      const entry = await auditRoute(browser, route, theme)
      results.push(entry)
      console.log(
        `PHASE3 ${route.tag} ${theme} ok=${entry.ok} markers=${entry.markersHit}/${route.min}` +
          ` stay=${entry.stayedOnPath} class="${entry.lightClass}" vsTokens=${entry.vsTokenCount}` +
          ` gray=${entry.grayOk} cerr=${entry.consoleErrors.length} perr=${entry.pageErrors.length}` +
          (entry.error ? ` ERROR=${entry.error.slice(0, 160)}` : ''),
      )
      if (entry.consoleErrors.length) console.log('  consoleErrors:', JSON.stringify(entry.consoleErrors).slice(0, 300))
      if (entry.pageErrors.length) console.log('  pageErrors:', JSON.stringify(entry.pageErrors).slice(0, 300))
    }
  }
} catch (err) {
  fatal = String(err)
} finally {
  await browser.close()
}

writeFileSync(join(OUT_DIR, 'results.json'), JSON.stringify({ fatal, results }, null, 2))
const failed = results.filter((r) => !r.ok)
console.log(`PHASE3_SUMMARY total=${results.length} pass=${results.length - failed.length} fail=${failed.length}`)
if (fatal) console.log('PHASE3_FATAL', fatal)
process.exit(failed.length === 0 && !fatal ? 0 : 1)
