/**
 * Smart Score Studio 验收 A(R5 Agent X):
 *   音频上传 → Basic Pitch 转录(真实任务队列) → 编辑 → 播放(光标同步) →
 *   Workspace 保存 → 重新打开 → 导出 MIDI(真实字节)。
 * 全程真实后端(loopback uvicorn + 常驻 worker); 失败输出页面状态诊断,
 * 禁止空 catch 吞错。/ Acceptance A: full loop with the REAL backend queue.
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8901'
const EXEC = process.env.CHROMIUM_PATH
const WAV = process.env.E2E_WAV
const SHOT = process.env.E2E_SHOT ?? '/tmp/ss_a_failure.png'

let browser = null
let page = null
const pageErrors = []
const httpErrors = []

let exitCode = 0
try {
  assert.ok(WAV, 'E2E_WAV env required')
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
  })
  page = await browser.newPage()
  page.on('pageerror', (e) => { if (pageErrors.length < 20) pageErrors.push(String(e)) })
  page.on('requestfailed', (r) => {
    if (r.url().includes('/api/')) {
      ;(page.__failedRequests ??= []).push(`${r.method()} ${r.url()} :: ${r.failure()?.errorText}`)
    }
  })
  page.on('response', (r) => {
    if (r.status() >= 400 && httpErrors.length < 30) httpErrors.push(`${r.status()} ${r.url()}`)
  })

  await page.goto(`${BASE}/scores`, { waitUntil: 'load', timeout: 30000 })
  await page.getByTestId('audio-to-score-panel').waitFor({ timeout: 15000 })

  // 1) 上传音频并提交转录(真实队列 + Basic Pitch worker)
  // 先等 studio store 的后端探测完成(否则 submit 在 !backendHealth 处早退,
  // 不发任何请求 — 上轮实证)。/ Wait for the backend probe before submitting.
  await page.waitForFunction(
    () => document.body.textContent?.includes('Connected to self-hosted'),
    null, { timeout: 30000 })
  await page.setInputFiles('[data-testid="audio-file-input"]', WAV)
  await page.getByTestId('transcribe-submit').click()
  // 提交后必须出现 tx-status 或 tx-error(二选一) — 否则如实失败并打印错误面
  await page.waitForFunction(
    () => document.querySelector('[data-testid="tx-status"]')
      || document.querySelector('.text-error'),
    null, { timeout: 30000 })
  await page.waitForFunction(
    () => document.querySelector('[data-testid="tx-status"]')?.textContent?.includes('queued')
      || document.querySelector('[data-testid="tx-status"]')?.textContent?.includes('running')
      || document.querySelector('[data-testid="tx-status"]')?.textContent?.includes('succeeded'),
    null, { timeout: 30000 })
  // 2) 等待真实 worker 完成(轮询由页面驱动)
  await page.waitForFunction(
    () => document.querySelector('[data-testid="tx-status"]')?.textContent?.includes('succeeded'),
    null, { timeout: 240000 })
  console.log('A1 TRANSCRIBE_SUCCEEDED')

  // 3) 音符表格已载入(真实转录结果)
  await page.getByTestId('ss-note-table').waitFor({ timeout: 15000 })
  const nRows = await page.locator('[data-testid="ss-note-table"] tbody tr').count()
  assert.ok(nRows >= 1, `expected >=1 transcribed rows, got ${nRows}`)
  console.log(`A2 NOTES_LOADED rows=${nRows}`)

  // 4) 编辑: 修改第一个音符音高(草稿) → 提交(服务器覆盖层)
  const pitchInput = page.getByTestId('ss-note-pitch-1')
  const before = await pitchInput.inputValue()
  await pitchInput.fill(String(Number(before) === 67 ? 69 : 67))
  await pitchInput.press('Enter')
  await page.getByTestId('ss-commit').click()
  await page.waitForFunction(
    () => { const el = document.querySelector('[data-testid="ss-commit"]'); return el && el.disabled },
    null, { timeout: 30000 })
  console.log('A3 EDIT_COMMITTED')

  // 5) 播放: 光标与乐谱同步(pr-cursor 出现并推进)
  await page.getByTestId('ss-play-all').click()
  // 修正(R5 主代理, 51479006 实证): SVG 竖线几何宽度为 0, Playwright
  // 默认 visible 语义永判 hidden(光标 x1 实际在推进 47.7→55.8)。
  // 用 attached + x1 推进断言(下方已有 notStrictEqual)。
  // Fix (R5 main agent): an SVG vertical line has zero geometric width so
  // Playwright's default visibility check always reports hidden even while
  // the cursor advances (x1 47.7 -> 55.8 observed). Wait on attached state;
  // advancement is still asserted below.
  await page.locator('[data-testid="pr-cursor"]').waitFor({ state: 'attached', timeout: 15000 })
  const x1 = await page.locator('[data-testid="pr-cursor"]').getAttribute('x1')
  await page.waitForTimeout(900)
  const x2 = await page.locator('[data-testid="pr-cursor"]').getAttribute('x1')
  assert.notStrictEqual(x1, x2, 'play cursor did not advance')
  await page.getByTestId('ss-stop').click()
  console.log(`A4 PLAYBACK_SYNCED cursor ${x1} -> ${x2}`)

  // 6) Workspace 保存 → 重开
  await page.getByTestId('ws-save').click()
  await page.getByTestId('ws-status').waitFor({ timeout: 20000 })
  const savedTxt = await page.getByTestId('ws-status').textContent()
  assert.ok(savedTxt.startsWith('saved:'), `unexpected ws-status: ${savedTxt}`)
  await page.getByTestId('ws-refresh').click()
  await page.getByTestId('ws-open-1').waitFor({ timeout: 20000 })
  await page.getByTestId('ws-open-1').click()
  // 重开后管线溯源清空(pipeline-meta 消失) — 说明资产已重新载入
  await page.waitForFunction(
    () => document.querySelector('[data-testid="pipeline-meta"]') === null,
    null, { timeout: 15000 })
  await page.getByTestId('ss-note-table').waitFor({ timeout: 15000 })
  console.log(`A5 WORKSPACE_SAVE_REOPEN ${savedTxt}`)

  // 7) 导出 MIDI(真实服务端产物, MThd 头)
  const [dl] = await Promise.all([
    page.waitForEvent('download', { timeout: 30000 }),
    page.getByTestId('ss-export-midi').click(),
  ])
  const midiPath = await dl.path()
  const head = readFileSync(midiPath).subarray(0, 4).toString('latin1')
  assert.strictEqual(head, 'MThd', `exported file is not MIDI (head=${head})`)
  console.log(`A6 EXPORT_MIDI_OK ${await dl.suggestedFilename()}`)

  if (httpErrors.length > 0 && httpErrors.some((h) => !h.includes('/ensemble/instruments'))) {
    console.log('A_HTTP_NOTES', JSON.stringify(httpErrors.slice(0, 10)))
  }
  console.log('SCORE_STUDIO_A_OK')
} catch (e) {
  exitCode = 1
  console.error('SCORE_STUDIO_A_FAILED:', String(e).slice(0, 500))
  if (pageErrors.length) console.error('PAGE_ERRORS:', JSON.stringify(pageErrors.slice(0, 10)))
  if (httpErrors.length) console.error('HTTP_ERRORS:', JSON.stringify(httpErrors.slice(0, 15)))
  try {
    if (page) {
      // 提交面板/错误面文本(诊断 POST 未达的原因) / dump panel + error text
      const panel = await page.getByTestId('audio-to-score-panel').textContent().catch(() => '')
      if (panel) console.error('PANEL_TEXT:', panel.replace(/\s+/g, ' ').slice(0, 300))
      const failed = page.__failedRequests ?? []
      if (failed.length) console.error('REQ_FAILED:', JSON.stringify(failed.slice(0, 10)))
      await page.screenshot({ path: SHOT, fullPage: true })
      console.error('BODY_SNIPPET:', (await page.locator('body').textContent()).slice(0, 600))
      console.error('SHOT_SAVED', SHOT)
    }
  } catch { /* 截图失败不再吞掉主错误 */ }
} finally {
  if (browser) await browser.close()
}
process.exit(exitCode)
