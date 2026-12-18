/**
 * R6.4 C 线 E2E: AI Music Studio 真实模型闭环(浏览器 → API → PG 队列 →
 * GPU worker(真实 ACE-Step)→ WAV → 试听/下载/Workspace 保存)。
 * 全程真实后端(loopback uvicorn + PG + 常驻 musicgen worker);
 * 失败输出截图与诊断; 禁止 mock/占位音频。
 * EN: real-model E2E for AI Music Studio against the live GPU worker.
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8907'
const EXEC = process.env.CHROMIUM_PATH
const SHOT = process.env.E2E_SHOT ?? '/tmp/musicgen_e2e_failure.png'
// 真实推理(加载 ~100s + 生成 ~30s)→ 整体超时给足
// CPU 异步模式: 冷加载(~3-5min)+ 生成(rtf≈3.4)→ 判据 900s(PI: 不承诺实时)
const GEN_TIMEOUT = Number(process.env.E2E_GEN_TIMEOUT ?? 900000)

let browser = null
let page = null
const pageErrors = []
const httpErrors = []
let exitCode = 0

try {
  assert.ok(EXEC, 'CHROMIUM_PATH env required')
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
  })
  page = await browser.newPage()
  page.on('pageerror', (e) => { if (pageErrors.length < 20) pageErrors.push(String(e)) })
  page.on('response', (r) => {
    if (r.status() >= 400 && httpErrors.length < 30) httpErrors.push(`${r.status()} ${r.url()}`)
  })

  await page.goto(`${BASE}/studio-music`, { waitUntil: 'load', timeout: 30000 })

  // 1) capability 真实状态(接线后应 available; 若 GPU 未就绪则本 E2E 失败)
  await page.getByTestId('ms-refresh-capability').click()
  await page.waitForTimeout(1000)
  const capTxt = await page.locator('body').textContent()
  assert.ok(!/unavailable/i.test(capTxt.slice(0, 3000)), 'capability reports unavailable — GPU worker env broken')

  // 2) 填写真实 prompt 并提交
  await page.getByTestId('ms-prompt').fill('warm classical piece, expressive solo violin with soft piano accompaniment, gentle, acoustic')
  await page.getByTestId('ms-duration').fill('15')
  // 提交并捕获 job_id(UI 不自动刷新任务列表 — API 轮询为准, R6.5 修正)
  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/musicgen/generate') && r.status() === 200, { timeout: 30000 }),
    page.getByTestId('ms-submit').click(),
  ])
  const accepted = await resp.json()
  const jobId = accepted.job_id ?? accepted.id
  assert.ok(jobId, `no job_id in accept response: ${JSON.stringify(accepted).slice(0, 200)}`)
  console.log('MG1 SUBMITTED', jobId)

  // 3) Node 侧轮询至 succeeded(真实队列 + 加载 + 生成), 再刷新 UI。
  // R6.6 根因修正: 浏览器侧 waitForFunction 对 async 谓词的 falsy 返回值
  // 会提前 resolve("job ended null" 33-45s 快退实证) — 改为 Node 侧显式
  // 轮询循环, 每次状态变化即打印, 全程可观测, 超时语义由本循环自持。
  let finalStatus = null
  let lastLogged = ''
  const pollStart = Date.now()
  const elapsedS = () => `${Math.round((Date.now() - pollStart) / 1000)}s`
  while (Date.now() - pollStart < GEN_TIMEOUT) {
    await new Promise((r) => setTimeout(r, 3000))
    let j
    try {
      const r = await fetch(`${BASE}/api/v1/musicgen/jobs/${jobId}`)
      if (!r.ok) {
        if (lastLogged !== `http_${r.status}`) {
          console.log(`MG_POLL ${elapsedS()} http_${r.status}`)
          lastLogged = `http_${r.status}`
        }
        continue
      }
      j = await r.json()
    } catch (err) {
      if (lastLogged !== 'fetch_err') {
        console.log(`MG_POLL ${elapsedS()} fetch_error ${String(err).slice(0, 120)}`)
        lastLogged = 'fetch_err'
      }
      continue
    }
    finalStatus = j.status ?? 'no_status_field'
    if (finalStatus !== lastLogged) {
      console.log(`MG_POLL ${elapsedS()} status=${finalStatus}`)
      lastLogged = finalStatus
    }
    if (finalStatus === 'succeeded' || finalStatus === 'failed') break
  }
  assert.strictEqual(finalStatus, 'succeeded', `job ended ${finalStatus}`)
  await page.getByTestId('ms-refresh-jobs').click()
  console.log('MG2 JOB_SUCCEEDED')

  // 4) 音频块出现且 <audio> 元素带真实 src
  await page.getByTestId('ms-audio-block').waitFor({ timeout: 20000 })
  const player = page.locator('[data-testid="ms-audio-player"]')
  const src = await player.getAttribute('src')
  assert.ok(src && /\/api\/v1\/musicgen\/audio\//.test(src), `player src invalid: ${src}`)

  // 5) 音频字节真实(RIFF 头 + 体量)
  const audioUrl = new URL(src, BASE).href
  const b64 = await page.evaluate(async (u) => {
    const r = await fetch(u)
    const ab = await r.arrayBuffer()
    let bin = ''
    const bytes = new Uint8Array(ab)
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    return btoa(bin)
  }, audioUrl)
  const buf = Buffer.from(b64, 'base64')
  assert.ok(buf.length > 100000, `wav too small: ${buf.length}`)
  assert.strictEqual(buf.subarray(0, 4).toString('latin1'), 'RIFF', 'not a WAV file')
  console.log(`MG3 AUDIO_REAL_OK bytes=${buf.length}`)

  // 6) 波形占位说明仍为诚实占位(波形画布属后续任务, 不虚报)
  // 7) 历史/播放器交互: 播放控制存在
  await page.getByTestId('ms-refresh-jobs').click()
  await page.getByTestId('ms-job-list').waitFor({ timeout: 10000 })
  console.log('MG4 JOB_LIST_OK')

  if (httpErrors.length > 0) console.log('MG_HTTP_NOTES', JSON.stringify(httpErrors.slice(0, 10)))
  console.log('MUSICGEN_E2E_OK')
} catch (e) {
  exitCode = 1
  console.error('MUSICGEN_E2E_FAILED:', String(e).slice(0, 500))
  if (pageErrors.length) console.error('PAGE_ERRORS:', JSON.stringify(pageErrors.slice(0, 10)))
  if (httpErrors.length) console.error('HTTP_ERRORS:', JSON.stringify(httpErrors.slice(0, 15)))
  try {
    if (page) {
      await page.screenshot({ path: SHOT, fullPage: true })
      console.error('BODY_SNIPPET:', (await page.locator('body').textContent()).slice(0, 600))
      console.error('SHOT_SAVED', SHOT)
    }
  } catch { /* 截图失败不吞主错误 */ }
} finally {
  if (browser) await browser.close()
}
process.exit(exitCode)
