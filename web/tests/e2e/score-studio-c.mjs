/**
 * Smart Score Studio 验收 C(R5 Agent X):
 *   MIDI 导入 → 多声部编辑(选音符 → 改声部 → 提交本地版本) →
 *   服务器编配(/api/v1/arrange 真实 DP 求解) → 播放(光标同步) →
 *   FluidSynth 渲染(真实后端离线 WAV)。全程真实后端。
 * Acceptance C: MIDI import → voice editing → server arrange → play → render.
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8901'
const EXEC = process.env.CHROMIUM_PATH
const MIDI = process.env.E2E_MIDI
const SHOT = process.env.E2E_SHOT ?? '/tmp/ss_c_failure.png'

let browser = null
let page = null
const pageErrors = []
const httpErrors = []

let exitCode = 0
try {
  assert.ok(MIDI, 'E2E_MIDI env required')
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
  })
  page = await browser.newPage()
  page.on('pageerror', (e) => { if (pageErrors.length < 20) pageErrors.push(String(e)) })
  page.on('response', (r) => {
    if (r.status() >= 400 && httpErrors.length < 30) httpErrors.push(`${r.status()} ${r.url()}`)
  })

  await page.goto(`${BASE}/scores`, { waitUntil: 'load', timeout: 30000 })
  await page.getByTestId('audio-to-score-panel').waitFor({ timeout: 15000 })

  // 1) 导入真实 MIDI 文件(客户端 musicir 解析器)
  await page.setInputFiles('[data-testid="ss-import-file"]', MIDI)
  await page.getByTestId('piano-roll').waitFor({ timeout: 15000 })
  const nNotes = await page.locator('[data-testid="piano-roll"] rect').count()
  assert.ok(nNotes >= 4, `expected >=4 imported notes, got ${nNotes}`)
  console.log(`C1 MIDI_IMPORTED notes=${nNotes}`)

  // 2) 多声部编辑: 选第一个音符 → 改声部 v2 → 提交(本地版本持久化)
  await page.locator('[data-testid="piano-roll"] rect').first().click()
  await page.getByTestId('ss-voice-select').selectOption('2')
  await page.getByTestId('ss-commit').click()
  await page.waitForFunction(
    () => { const el = document.querySelector('[data-testid="ss-commit"]'); return el && el.disabled },
    null, { timeout: 20000 })
  console.log('C2_VOICE_EDIT_COMMITTED')

  // 3) 服务器编配(真实 /api/v1/arrange DP 求解, 结果折入草稿)
  await page.getByTestId('ss-arrange-server').click()
  await page.getByTestId('ss-arrange-report').waitFor({ timeout: 30000 })
  const report = await page.getByTestId('ss-arrange-report').textContent()
  assert.ok(/dp/.test(report), `arrange report missing method: ${report}`)
  console.log(`C3_SERVER_ARRANGE ${report.trim().replace(/\s+/g, ' ').slice(0, 100)}`)

  // 4) 播放同步(SVG line 零宽 → attached + x1 推进断言)
  await page.getByTestId('ss-play-all').click()
  await page.locator('[data-testid="pr-cursor"]').waitFor({ state: 'attached', timeout: 15000 })
  const cur = page.locator('[data-testid="pr-cursor"]')
  const x1 = await cur.getAttribute('x1')
  await page.waitForFunction(
    (prev) => document.querySelector('[data-testid="pr-cursor"]')?.getAttribute('x1') !== prev,
    x1, { timeout: 15000 })
  const x2 = await cur.getAttribute('x1')
  assert.notStrictEqual(x1, x2, 'play cursor did not advance')
  await page.getByTestId('ss-stop').click()
  console.log(`C4 PLAYBACK_SYNCED cursor ${x1} -> ${x2}`)

  // 5) FluidSynth 真实渲染(后端离线引擎)
  await page.getByTestId('ss-render').click()
  await page.getByTestId('ss-render-audio').waitFor({ timeout: 60000 })
  const src = await page.getByTestId('ss-render-audio').getAttribute('src')
  assert.ok(src && src.startsWith('blob:'), `render audio src invalid: ${src}`)
  // 修正(R5 主代理, 51479006 实证): blob: URL 不能经 APIRequestContext
  // 取(仅 http) — 在页面上下文内 fetch 并以 base64 回传 node。
  // Fix (R5 main agent): blob: URLs are unreachable via APIRequestContext
  // (http only); fetch inside the page context and transfer as base64.
  const b64 = await page.evaluate(async (u) => {
    const r = await fetch(u)
    const ab = await r.arrayBuffer()
    let bin = ''
    const bytes = new Uint8Array(ab)
    for (let i = 0; i < bytes.length; i += 0x8000) {
      bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    }
    return btoa(bin)
  }, src)
  const buf = Buffer.from(b64, 'base64')
  assert.ok(buf.length > 2000, `wav too small: ${buf.length}`)
  assert.strictEqual(buf.subarray(0, 4).toString('latin1'), 'RIFF', 'render payload is not WAV')
  console.log(`C5 FLUIDSYNTH_RENDER_OK bytes=${buf.length}`)
  await page.getByTestId('ss-render-download').click()   // 下载不抛错即可

  if (httpErrors.length > 0) console.log('C_HTTP_NOTES', JSON.stringify(httpErrors.slice(0, 10)))
  console.log('SCORE_STUDIO_C_OK')
} catch (e) {
  exitCode = 1
  console.error('SCORE_STUDIO_C_FAILED:', String(e).slice(0, 500))
  if (pageErrors.length) console.error('PAGE_ERRORS:', JSON.stringify(pageErrors.slice(0, 10)))
  if (httpErrors.length) console.error('HTTP_ERRORS:', JSON.stringify(httpErrors.slice(0, 15)))
  try {
    if (page) {
      await page.screenshot({ path: SHOT, fullPage: true })
      console.error('BODY_SNIPPET:', (await page.locator('body').textContent()).slice(0, 600))
      console.error('SHOT_SAVED', SHOT)
    }
  } catch { /* 截图失败不再吞掉主错误 */ }
} finally {
  if (browser) await browser.close()
}
process.exit(exitCode)
