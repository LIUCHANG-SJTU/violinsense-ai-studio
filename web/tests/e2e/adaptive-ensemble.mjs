/**
 * Adaptive Ensemble 独立浏览器验收(V0.5-E R5: 修复诊断作用域缺陷)。
 * browser/page 声明在 try 外(catch 可访问); 完整事件监听; 失败时输出
 * 页面状态+诊断帧(禁止空 catch 吞错 — 评审 P0.1)。
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8901'
const EXEC = process.env.CHROMIUM_PATH
const SHOT = process.env.E2E_SHOT ?? '/tmp/ae_e2e_failure.png'

let browser = null
let page = null
const pageErrors = []
const wsErrors = []
const wsFrames = { sent: 0, received: 0 }
const failedRequests = []
const httpErrors = []
const MAX_LOG = 40

let exitCode = 0
try {
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
  })
  page = await browser.newPage()
  // 完整诊断监听(导航前注册, 评审 1.2)
  page.on('pageerror', (e) => {
    if (pageErrors.length < MAX_LOG) pageErrors.push(String(e))
  })
  page.on('console', (m) => {
    const t = m.text()
    if (m.type() === 'error' && pageErrors.length < MAX_LOG
        && !t.includes('ERR_CERT_AUTHORITY_INVALID'))
      pageErrors.push(`console: ${t.slice(0, 200)}`)
  })
  page.on('requestfailed', (r) => {
    if (r.url().includes('/api/') && failedRequests.length < MAX_LOG)
      failedRequests.push(`${r.method()} ${r.url()} :: ${r.failure()?.errorText}`)
  })
  page.on('response', (r) => {
    if (r.status() >= 400 && httpErrors.length < MAX_LOG)
      httpErrors.push(`${r.status()} ${r.url()}`)
  })
  page.on('websocket', (w) => {
    w.on('socketerror', (e) => {
      if (wsErrors.length < MAX_LOG) wsErrors.push(`socketerror: ${e}`)
    })
    w.on('close', () => wsFrames.close = true)
  })
  page.on('crash', () => pageErrors.push('PAGE_CRASH'))

  await page.goto(`${BASE}/ensemble`, { waitUntil: 'load', timeout: 20000 })
  await page.getByTestId('adaptive-ensemble-panel')
    .waitFor({ timeout: 15000 })

  await page.getByTestId('ae-start').click()
  await page.waitForFunction(
    () => document.querySelector('[data-testid="ae-engine-state"]')
      ?.textContent?.includes('ready'), null, { timeout: 20000 })
  await page.waitForFunction(
    () => document.querySelector('[data-testid="ae-ws-state"]')
      ?.textContent?.includes('ready'), null, { timeout: 20000 })

  // 分层推进(评审 Task 4): 逐阶段断言, 不直等最终态
  await page.waitForFunction(() => {
    const d = window.__aeDiag
    return d && d.committed.length >= 1
  }, null, { timeout: 15000 })
  await page.waitForFunction(() => {
    const d = window.__aeDiag
    return d && d.noteOnKeys.length >= 1
  }, null, { timeout: 20000 })
  await page.waitForFunction(() => {
    const d = window.__aeDiag
    return d && Math.max(...d.committed.filter((c) => c !== null)) >= 7
  }, null, { timeout: 90000 })   // 首跑含采样渲染, 预热后仍留余量
  await page.waitForFunction(() => window.__aeDiag?.finished === true,
                             null, { timeout: 90000 })

  const diag = await page.evaluate(() => window.__aeDiag)
  assert.ok(diag, '诊断状态缺失')
  assert.equal(diag.noteOnKeys.length, 9,
    `伴奏应为 9 音, 实发 ${diag.noteOnKeys.length}`)
  assert.equal(new Set(diag.noteOnKeys).size, 9, '存在重复触发')
  assert.equal(diag.noteOffKeys.length, 9, 'Off 数不等于 9')
  assert.ok(diag.committed.every((c, i, a) => i === 0 || c >= a[i - 1]),
    'committed 倒退')
  await page.waitForFunction(() => window.__aeDiag?.activeVoices === 0,
                             null, { timeout: 15000 })

  assert.deepEqual(pageErrors, [], `页面异常: ${pageErrors.join('; ')}`)
  assert.deepEqual(wsErrors, [], `WS 错误: ${wsErrors.join('; ')}`)
  assert.deepEqual(failedRequests, [], `请求失败: ${failedRequests.join('; ')}`)
  console.log(`AE_E2E_PASS frames(sent=${wsFrames.sent}) ` +
    `9/9 音符 零残留 零异常`)
} catch (e) {
  exitCode = 1
  console.error('AE_E2E_FAIL:', String(e).slice(0, 300))
  // 作用域修复后: page 可访问; isClosed 防二次异常(评审 P0.1)
  if (page && !page.isClosed()) {
    try {
      const dump = await page.evaluate(() => ({
        url: location.href,
        readyState: document.readyState,
        title: document.title,
        diag: window.__aeDiag ?? null,
        ws: document.querySelector('[data-testid="ae-ws-state"]')?.textContent ?? null,
        engine: document.querySelector('[data-testid="ae-engine-state"]')?.textContent ?? null,
      }))
      console.error('AE_E2E_DIAG:', JSON.stringify(dump))
      await page.screenshot({ path: SHOT })
      console.error('AE_E2E_SHOT:', SHOT)
    } catch (de) {
      console.error('AE_E2E_DIAG_ALSO_FAILED:', String(de).slice(0, 200))
    }
  } else {
    console.error('AE_E2E_PAGE_CLOSED_OR_NULL')
  }
  console.error('AE_E2E_EVENTS:',
    JSON.stringify({ pageErrors: pageErrors.slice(-8), wsErrors,
                     failedRequests: failedRequests.slice(-5),
                     httpErrors: httpErrors.slice(-5) }))
} finally {
  await browser?.close()
}
process.exit(exitCode)
