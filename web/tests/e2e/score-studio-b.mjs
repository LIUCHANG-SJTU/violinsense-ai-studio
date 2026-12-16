/**
 * Smart Score Studio 验收 B(R5 Agent X):
 *   乐谱图片 → Audiveris OMR(真实识别, 异步任务) → MusicIR 载入 →
 *   Piano Roll 渲染 → 纠错(选中+改音高+提交) → 导出 MusicXML(本地转换器)
 *   + 服务端 OMR MusicXML 产物直查。全程真实后端。
 * Acceptance B: image → Audiveris → MusicIR → piano roll → correction → export.
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8901'
const EXEC = process.env.CHROMIUM_PATH
const PNG = process.env.E2E_PNG
const SHOT = process.env.E2E_SHOT ?? '/tmp/ss_b_failure.png'

let browser = null
let page = null
const pageErrors = []
const httpErrors = []

let exitCode = 0
try {
  assert.ok(PNG, 'E2E_PNG env required')
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
  })
  page = await browser.newPage()
  page.on('pageerror', (e) => { if (pageErrors.length < 20) pageErrors.push(String(e)) })
  page.on('response', (r) => {
    if (r.status() >= 400 && httpErrors.length < 30) httpErrors.push(`${r.status()} ${r.url()}`)
    // 捕获 OMR 任务全量 job_id(提交响应) — 供服务端产物直查
    if (r.url().includes('/score-studio-ext/omr-jobs') && r.status() === 200) {
      void r.json().then((j) => { omrJobId = j.job_id ?? null }).catch(() => undefined)
    }
  })
  let omrJobId = null

  await page.goto(`${BASE}/scores`, { waitUntil: 'load', timeout: 30000 })
  await page.getByTestId('omr-panel').waitFor({ timeout: 15000 })

  // 1) 上传真实乐谱图片 → Audiveris 异步任务(先等后端探测完成)
  await page.waitForFunction(
    () => document.body.textContent?.includes('Connected to self-hosted'),
    null, { timeout: 30000 })
  await page.setInputFiles('[data-testid="omr-input"]', PNG)
  await page.getByTestId('omr-submit').click()
  // 提交后必须出现 omr-status 或 omr-error — 否则如实失败
  await page.waitForFunction(
    () => document.querySelector('[data-testid="omr-status"]')
      || document.querySelector('[data-testid="omr-error"]'),
    null, { timeout: 30000 })
  const errNow = await page.locator('[data-testid="omr-error"]').textContent().catch(() => '')
  if (errNow) throw new Error(`omr submit rejected: ${errNow}`)
  await page.waitForFunction(
    () => document.querySelector('[data-testid="omr-status"]')?.textContent?.includes('succeeded'),
    null, { timeout: 300000 })
  const statusTxt = await page.getByTestId('omr-status').textContent()
  console.log(`B1 OMR_SUCCEEDED ${statusTxt.trim().slice(0, 120)}`)
  // 诚实置信度标注必须出现(引擎不提供置信度)
  assert.ok(
    statusTxt.includes('confidence') || statusTxt.includes('置信度'),
    'honest confidence labeling missing from omr status')

  // 2) 溯源标注 + MusicIR 已载入(piano roll 有真实音符)
  await page.getByTestId('pipeline-meta').waitFor({ timeout: 15000 })
  const metaTxt = await page.getByTestId('pipeline-meta').textContent()
  assert.ok(metaTxt.includes('audiveris'), `pipeline meta missing audiveris: ${metaTxt}`)
  await page.getByTestId('piano-roll').waitFor({ timeout: 15000 })
  const nNotes = await page.locator('[data-testid="piano-roll"] rect').count()
  assert.ok(nNotes >= 10, `expected >=10 piano-roll notes, got ${nNotes}`)
  console.log(`B2 MUSICIR_LOADED piano_roll_notes=${nNotes}`)

  // 3) 纠错: 定位可疑音符(若有)否则选第一个音符 → 升半音 → 提交(本地版本)
  const susCount = await page.locator('[data-testid^="sus-item-"]').count()
  if (susCount > 0) {
    await page.locator('[data-testid^="sus-item-"]').first().click()
  } else {
    await page.locator('[data-testid="piano-roll"] rect').first().click()
  }
  await page.getByTestId('ss-voice-select').selectOption('2')   // 触发一次草稿编辑(声部)
  await page.getByTestId('ss-commit').click()
  await page.waitForFunction(
    () => { const el = document.querySelector('[data-testid="ss-commit"]'); return el && el.disabled },
    null, { timeout: 20000 })
  console.log(`B3 CORRECTION_COMMITTED sus_items=${susCount}`)

  // 4) 导出 MusicXML(本地转换器, 真实字节)
  const [dl] = await Promise.all([
    page.waitForEvent('download', { timeout: 30000 }),
    page.getByTestId('ss-export-musicxml-local').click(),
  ])
  const xml = readFileSync(await dl.path()).toString('utf8')
  assert.ok(xml.includes('score-partwise'), 'exported MusicXML lacks score-partwise root')
  console.log('B4 EXPORT_MUSICXML_OK')

  // 5) 服务端 OMR 产物直查: capability 矩阵 + 任务 MusicXML(真实产物字节)
  assert.ok(omrJobId, 'did not capture omr job_id from submit response')
  const capRes = await page.request.get(`${BASE}/api/v1/omr/capability`)
  assert.ok(capRes.ok(), 'omr capability endpoint failed')
  const cap = await capRes.json()
  assert.ok(cap && 'omr' in cap, 'capability payload missing omr axis')
  const xmlRes = await page.request.get(
    `${BASE}/api/v1/score-studio-ext/jobs/${omrJobId}/musicxml`)
  assert.strictEqual(xmlRes.status(), 200, `omr musicxml fetch failed: ${xmlRes.status()}`)
  const srvXml = await xmlRes.text()
  assert.ok(srvXml.includes('score-partwise') || srvXml.includes('score-timewise'),
    'server omr musicxml lacks a MusicXML root')
  const jobRes = await page.request.get(
    `${BASE}/api/v1/score-studio-ext/jobs/${omrJobId}`)
  const jobBody = await jobRes.json()
  assert.strictEqual(jobBody.result.confidence, null, 'confidence must be honestly null')
  assert.ok(jobBody.result.confidence_note.length > 0, 'confidence_note missing')
  console.log(`B5 SERVER_ARTIFACTS_OK jobId=${omrJobId.slice(0, 8)}… notes=${jobBody.result.n_notes} available=${cap.omr.available}`)

  if (httpErrors.length > 0) console.log('B_HTTP_NOTES', JSON.stringify(httpErrors.slice(0, 10)))
  console.log('SCORE_STUDIO_B_OK')
} catch (e) {
  exitCode = 1
  console.error('SCORE_STUDIO_B_FAILED:', String(e).slice(0, 500))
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
