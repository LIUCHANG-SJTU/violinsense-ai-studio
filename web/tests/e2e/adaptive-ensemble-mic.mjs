/**
 * Adaptive Ensemble 麦克风输入模式浏览器验收(V1.0 工作流 E)。
 * Mic input-mode browser acceptance (V1.0 flow E).
 *
 * 与 adaptive-ensemble.mjs 同模式(独立 node 脚本 + 真实后端 + 真实 WS)。
 * Same pattern as adaptive-ensemble.mjs (standalone node + real backend/WS).
 *
 * 麦克风源 / Mic source: Chromium fake media device(--use-fake-device-
 * for-media-stream + --use-fake-ui-for-media-stream)— 无头环境无真实
 * 麦克风; fake 设备自动授权并输出合成音频。真实乐器麦克风验收保留为
 * 人工入口(本脚本验证链路: 权限→AudioWorklet→YIN→事件→observe)。
 * The fake device auto-grants permission; real-instrument acceptance stays
 * a human entry — this script verifies the full chain wiring.
 *
 * 运行 / Run (backend at E2E_BASE, default http://127.0.0.1:8901):
 *   CHROMIUM_PATH=... node tests/e2e/adaptive-ensemble-mic.mjs
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8901'
const EXEC = process.env.CHROMIUM_PATH
const SHOT = process.env.E2E_SHOT ?? '/tmp/ae_mic_e2e_failure.png'

let browser = null
let page = null
const pageErrors = []
const failedRequests = []
const httpErrors = []
const MAX_LOG = 40

let exitCode = 0
try {
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox',
           // fake 设备: 自动授权麦克风 + 合成音频源(无头环境标准做法)
           // (fake device: auto-grants mic, synthetic audio source)
           '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'],
  })
  page = await browser.newPage()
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
      failedRequests.push(`${r.method} ${r.url()}`)
  })
  page.on('response', (r) => {
    if (r.status() >= 400 && httpErrors.length < MAX_LOG)
      httpErrors.push(`${r.status()} ${r.url()}`)
  })

  await page.goto(`${BASE}/ensemble`, { waitUntil: 'load', timeout: 20000 })
  await page.getByTestId('adaptive-ensemble-panel')
    .waitFor({ timeout: 15000 })

  // 1) 输入模式选择器: 存在, 默认确定性回放(replay 行为不受影响)
  const modeSel = page.getByTestId('ae-input-mode')
  await modeSel.waitFor({ timeout: 10000 })
  assert.equal(await modeSel.inputValue(), 'replay', '默认应为 replay 模式')

  // 2) replay 模式不得出现麦克风状态行(诚实分离)
  assert.equal(await page.getByTestId('ae-mic-state').count(), 0,
    'replay 模式不应渲染麦克风状态行')

  // 3) 切到 mic 模式 → 状态行 + 诚实标注(单音 ≠ 多音转录)
  await modeSel.selectOption('mic')
  await page.getByTestId('ae-mic-state').waitFor({ timeout: 5000 })
  const panelText = await page.getByTestId('adaptive-ensemble-panel').textContent()
  assert.ok(panelText.includes('单音旋律'), '应注明单音旋律输入')
  assert.ok(panelText.includes('非多音转录'), '应诚实标注非多音转录')

  // 4) 开始 → 麦克风权限(fake 自动授权)+ AudioWorklet + WS 就绪
  await page.getByTestId('ae-start').click()
  await page.waitForFunction(
    () => document.querySelector('[data-testid="ae-mic-state"]')
      ?.textContent?.includes('ready'), null, { timeout: 20000 })
  await page.waitForFunction(
    () => document.querySelector('[data-testid="ae-ws-state"]')
      ?.textContent?.includes('ready'), null, { timeout: 20000 })

  // 5) 采集链路运行: fake 音频 → worklet 块 → YIN 帧 → 状态机事件 → observe。
  //    硬断言: YIN 帧计数 > 0(worklet→主线程→YIN 管线真实流动)。
  //    fake 设备音色因 chromium 版本而异 — 音高/voiced 相关只 INFO 记录,
  //    不硬断言(真实乐器麦克风验收保留人工入口)。
  await page.waitForFunction(
    () => (window.__aeMicDiag?.frames ?? 0) > 0, null, { timeout: 10000 })
    .catch(() => { throw new Error('worklet 块未到达主线程(YIN 帧计数=0)') })
  await page.waitForTimeout(4000)
  const micDiag = await page.evaluate(() => window.__aeMicDiag ?? null)
  const liveText = await page.getByTestId('ae-mic-live').count()
  const diag = await page.evaluate(() => window.__aeDiag ?? null)
  console.log(`AE_MIC_E2E_INFO live=${liveText} ` +
    `frames=${micDiag?.frames ?? 0} voiced=${micDiag?.voiced ?? 0} ` +
    `events=${micDiag?.events ?? 0} ` +
    `committed=${JSON.stringify(diag?.committed ?? [])} ` +
    `framesState=${diag?.framesState ?? 0}`)
  assert.ok((micDiag?.frames ?? 0) > 0, 'YIN 帧计数必须 > 0')

  // 6) 停止 → 麦克风随会话停止(状态机不跨会话残留)
  await page.getByTestId('ae-stop').click()
  await page.waitForFunction(
    () => document.querySelector('[data-testid="ae-mic-state"]')
      ?.textContent?.includes('stopped'), null, { timeout: 10000 })

  // 7) 显式错误断言: 运行期不应出现麦克风错误文本
  const errText = await page.evaluate(() =>
    document.querySelector('[data-testid="ae-mic-error"]')?.textContent ?? '')
  assert.equal(errText.trim(), '', `不应有麦克风错误: ${errText}`)

  assert.deepEqual(pageErrors, [], `页面异常: ${pageErrors.join('; ')}`)
  assert.deepEqual(failedRequests, [], `请求失败: ${failedRequests.join('; ')}`)
  assert.deepEqual(httpErrors.slice(0, 3), [], `HTTP 错误: ${httpErrors.join('; ')}`)
  console.log('AE_MIC_E2E_PASS mic 模式链路(权限→worklet→YIN→事件→WS observe)无异常')
} catch (e) {
  exitCode = 1
  console.error('AE_MIC_E2E_FAIL:', String(e).slice(0, 300))
  if (page && !page.isClosed()) {
    try {
      const dump = await page.evaluate(() => ({
        url: location.href,
        diag: window.__aeDiag ?? null,
        micDiag: window.__aeMicDiag ?? null,
        mic: document.querySelector('[data-testid="ae-mic-state"]')?.textContent ?? null,
        err: document.querySelector('[data-testid="ae-mic-error"]')?.textContent ?? null,
        ws: document.querySelector('[data-testid="ae-ws-state"]')?.textContent ?? null,
      }))
      console.error('AE_MIC_E2E_DIAG:', JSON.stringify(dump))
      await page.screenshot({ path: SHOT })
      console.error('AE_MIC_E2E_SHOT:', SHOT)
    } catch (de) {
      console.error('AE_MIC_E2E_DIAG_ALSO_FAILED:', String(de).slice(0, 200))
    }
  }
  console.error('AE_MIC_E2E_EVENTS:',
    JSON.stringify({ pageErrors: pageErrors.slice(-8),
                     failedRequests: failedRequests.slice(-5),
                     httpErrors: httpErrors.slice(-5) }))
} finally {
  await browser?.close()
}
process.exit(exitCode)
