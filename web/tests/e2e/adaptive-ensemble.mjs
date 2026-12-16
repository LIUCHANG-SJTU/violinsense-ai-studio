/**
 * Adaptive Ensemble 独立浏览器验收脚本(V0.5-E R4 — 绕开 Test Runner)。
 * 直接驱动 chromium: 真实后端 + 真实 WS + 真实采样 + 真实 WebAudio 引擎。
 * 断言失败非零退出; 失败保留截图 /tmp/ae_e2e_failure.png。
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8901'
const EXEC = process.env.CHROMIUM_PATH
const pageErrors = []
const wsErrors = []
const failedRequests = []

const browser = await chromium.launch({
  executablePath: EXEC,
  args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
})
let exitCode = 0
try {
  const page = await browser.newPage()
  page.on('pageerror', (e) => pageErrors.push(String(e)))
  page.on('requestfailed', (r) => {
    if (r.url().includes('/api/')) failedRequests.push(r.url())
  })
  await page.goto(BASE + '/ensemble', { waitUntil: 'load', timeout: 20000 })
  await page.getByTestId('adaptive-ensemble-panel').waitFor({ timeout: 15000 })

  await page.getByTestId('ae-start').click()
  await page.waitForFunction(
    () => document.querySelector('[data-testid="ae-engine-state"]')?.textContent?.includes('ready'),
    null, { timeout: 20000 })
  await page.waitForFunction(
    () => document.querySelector('[data-testid="ae-ws-state"]')?.textContent?.includes('ready'),
    null, { timeout: 20000 })

  // Demo 全程: committed 推进到 7(结构化诊断, 非字符串包含判断)
  await page.waitForFunction(() => {
    const d = window.__aeDiag
    return d && d.committed.length > 0 && Math.max(...d.committed) >= 7
  }, null, { timeout: 30000 })

  const diag = await page.evaluate(() => window.__aeDiag)
  assert.ok(diag, '诊断状态缺失')
  assert.equal(diag.noteOnKeys.length, 9, `伴奏应为 9 音, 实发 ${diag.noteOnKeys.length}`)
  assert.equal(new Set(diag.noteOnKeys).size, 9, '存在重复触发')
  const offKeys = diag.noteOffKeys
  assert.equal(new Set(offKeys).size, offKeys.length, 'Note Off 重复')
  for (const k of offKeys) assert.ok(diag.noteOnKeys.includes(k), `孤立 Off: ${k}`)
  assert.ok(diag.committed.every((c, i, a) => i === 0 || c >= a[i - 1]), 'committed 倒退')

  // 尾音收尽(DRAINING→STOP) → 零残留
  await page.waitForFunction(() => window.__aeDiag?.finished === true, null, { timeout: 30000 })
  const after = await page.evaluate(() => window.__aeDiag.activeVoices)
  assert.equal(after, 0, `结束残留声部: ${after}`)

  // 用户停止 → 零残留 + 无异常
  await page.getByTestId('ae-stop').click()
  await page.waitForTimeout(400)
  const postStop = await page.evaluate(() => window.__aeDiag.activeVoices)
  assert.equal(postStop, 0)

  assert.deepEqual(pageErrors, [], `页面 JS 异常: ${pageErrors.join('; ')}`)
  assert.deepEqual(wsErrors, [], `WS 错误: ${wsErrors.join('; ')}`)
  assert.deepEqual(failedRequests, [], `采样请求失败: ${failedRequests.join('; ')}`)
  console.log('AE_E2E_PASS 9/9 伴奏音符, 零残留, 零异常')
} catch (e) {
  exitCode = 1
  let diagDump = 'unavailable'
  try {
    diagDump = await page.evaluate(() => JSON.stringify({
      diag: window.__aeDiag,
      ws: document.querySelector('[data-testid="ae-ws-state"]')?.textContent,
      engine: document.querySelector('[data-testid="ae-engine-state"]')?.textContent,
      frames: window.__aeDiag?.committed?.length ?? 0,
    }))
  } catch { /* page may be gone */ }
  console.error('AE_E2E_FAIL:', e.message)
  console.error('AE_E2E_DIAG:', diagDump)
  try {
    await page.screenshot({ path: `logs/ae_e2e_failure.png` })
  } catch { /* ignore */ }
} finally {
  await browser.close()
}
process.exit(exitCode)
