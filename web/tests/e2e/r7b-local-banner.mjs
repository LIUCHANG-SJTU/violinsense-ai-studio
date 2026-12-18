// 聚焦核查: 浏览器本地模式下 /studio-music 的 ms-banner-local 诚实横幅。
// Focused check: the honest local-mode banner on /studio-music (apiBase='').
import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const BASE = (process.env.E2E_BASE ?? 'http://127.0.0.1:8926').replace(/\/$/, '')
const EXEC = process.env.CHROMIUM_PATH
assert.ok(EXEC, 'CHROMIUM_PATH required')
const browser = await chromium.launch({ executablePath: EXEC, args: ['--no-sandbox'] })
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } })
const errs = []
page.on('pageerror', (e) => errs.push(String(e)))

await page.goto(`${BASE}/`, { waitUntil: 'load' })
await page.evaluate(() => localStorage.removeItem('violinsense_api_base'))
await page.goto(`${BASE}/studio-music`, { waitUntil: 'load', timeout: 30000 })
// 横幅是纯 useMemo(无异步), 给 SPA 水合 6s 余量
let bannerLocal = 0, bannerTestId = '', submitDisabled = null, bannerTitle = ''
for (let i = 0; i < 12; i++) {
  await page.waitForTimeout(500)
  bannerTestId = await page.evaluate(() =>
    document.querySelector('section[data-testid^="ms-banner-"]')?.getAttribute('data-testid') ?? 'none')
  bannerLocal = await page.locator('[data-testid="ms-banner-local"]').count()
  if (bannerLocal > 0) break
}
submitDisabled = await page.evaluate(() => {
  const el = document.querySelector('[data-testid="ms-submit"]')
  return el ? el.disabled || el.getAttribute('aria-disabled') === 'true' : null
})
bannerTitle = await page.evaluate(() =>
  document.querySelector('section[data-testid^="ms-banner-"]')?.textContent?.slice(0, 120) ?? '')
console.log(`LOCAL_BANNER banner_local=${bannerLocal > 0} testid=${bannerTestId} submit_disabled=${submitDisabled} pageErrors=${errs.length}`)
console.log(`LOCAL_BANNER title="${bannerTitle}"`)
await browser.close()
process.exit(bannerLocal > 0 && submitDisabled === true && errs.length === 0 ? 0 : 1)
