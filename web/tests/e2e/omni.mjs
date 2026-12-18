/**
 * R6.6 P0-2 E2E: AI Maestro × Qwen2.5-Omni 真实音频理解闭环。
 * 浏览器上传 440Hz 正弦测试音(合成测试信号, 如实标注)+ 频率提问 →
 * POST /api/v1/omni/analyze 入队(job_type="omni")→ 常驻 CPU worker
 * 真实 Thinker 推理 → 回答文本回显。判据: 回答非空且含 440 —
 * 频率问答可客观验证; 全程真实后端, 禁止 mock/占位文本。
 * EN: real-model E2E for the Maestro Omni loop against the live CPU worker;
 * judgment = non-empty real answer that names the 440 Hz tone.
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8909'
const EXEC = process.env.CHROMIUM_PATH
const SHOT = process.env.E2E_SHOT ?? '/tmp/omni_e2e_failure.png'
const WAV = process.env.E2E_OMNI_WAV ?? ''
// 真实推理: 模型冷加载 ~3-5min + CPU 音频 QA 分钟级 → 判据 25min
const GEN_TIMEOUT = Number(process.env.E2E_GEN_TIMEOUT ?? 1500000)

let browser = null
let page = null
const pageErrors = []
const httpErrors = []
let exitCode = 0

try {
  assert.ok(EXEC, 'CHROMIUM_PATH env required')
  assert.ok(WAV, 'E2E_OMNI_WAV env required')
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
  })
  page = await browser.newPage()
  page.on('pageerror', (e) => { if (pageErrors.length < 20) pageErrors.push(String(e)) })
  page.on('response', (r) => {
    if (r.status() >= 400 && httpErrors.length < 30) httpErrors.push(`${r.status()} ${r.url()}`)
  })

  await page.goto(`${BASE}/maestro`, { waitUntil: 'load', timeout: 30000 })

  // 1) Omni 面板在
  await page.getByTestId('maestro-omni').waitFor({ timeout: 20000 })

  // 2) 上传 440Hz 测试音 + 填写频率提问(可客观验证)
  await page.getByTestId('maestro-omni-file').setInputFiles(WAV)
  await page.getByTestId('maestro-omni-question')
    .fill('这段音频的主要频率是多少?请给出以 Hz 为单位的数值。')
  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/omni/analyze') && r.status() === 200, { timeout: 30000 }),
    page.getByTestId('maestro-omni-submit').click(),
  ])
  const accepted = await resp.json()
  const jobId = accepted.job_id
  assert.ok(jobId, `no job_id in accept response: ${JSON.stringify(accepted).slice(0, 200)}`)
  console.log('OM1 SUBMITTED', jobId)

  // 3) Node 侧轮询至 succeeded — 浏览器侧 waitForFunction 对 async 谓词的
  // falsy 返回会提前 resolve(musicgen E2E 12 轮教训, R6.6 修正), 沿用
  // Node 侧显式循环 + 逐次打印。
  let finalStatus = null
  let lastLogged = ''
  const pollStart = Date.now()
  const elapsedS = () => `${Math.round((Date.now() - pollStart) / 1000)}s`
  while (Date.now() - pollStart < GEN_TIMEOUT) {
    await new Promise((r) => setTimeout(r, 5000))
    let j
    try {
      const r = await fetch(`${BASE}/api/v1/omni/jobs/${jobId}`)
      if (!r.ok) {
        if (lastLogged !== `http_${r.status}`) {
          console.log(`OM_POLL ${elapsedS()} http_${r.status}`)
          lastLogged = `http_${r.status}`
        }
        continue
      }
      j = await r.json()
    } catch (err) {
      if (lastLogged !== 'fetch_err') {
        console.log(`OM_POLL ${elapsedS()} fetch_error ${String(err).slice(0, 120)}`)
        lastLogged = 'fetch_err'
      }
      continue
    }
    finalStatus = j.status ?? 'no_status_field'
    if (finalStatus !== lastLogged) {
      console.log(`OM_POLL ${elapsedS()} status=${finalStatus}`)
      lastLogged = finalStatus
    }
    if (finalStatus === 'succeeded' || finalStatus === 'failed') break
  }
  assert.strictEqual(finalStatus, 'succeeded', `job ended ${finalStatus}`)

  // 4) 回答真实: 非空 + 含 440(合成测试信号的客观事实)
  const ansRes = await fetch(`${BASE}/api/v1/omni/answer/${jobId}`)
  assert.ok(ansRes.ok, `answer fetch http_${ansRes.status}`)
  const answer = await ansRes.text()
  // 简短事实型回答是正当形态(实测 "440.0 Hz" 8 字符) — 非空即可,
  // 客观判据交给 440 频率断言
  assert.ok(answer.trim().length >= 4, `answer too short: ${JSON.stringify(answer.slice(0, 100))}`)
  assert.ok(/440/.test(answer), `answer does not mention 440: ${answer.slice(0, 200)}`)
  console.log(`OM2 ANSWER_REAL_OK chars=${answer.length}`)

  // 5) UI 回显: 面板回答区出现且含频率
  await page.getByTestId('maestro-omni-answer').waitFor({ timeout: 60000 })
  const uiText = await page.getByTestId('maestro-omni-answer').textContent()
  assert.ok(/440/.test(uiText ?? ''), `UI answer missing frequency: ${(uiText ?? '').slice(0, 120)}`)
  console.log('OM3 UI_ANSWER_OK')

  if (httpErrors.length > 0) console.log('OM_HTTP_NOTES', JSON.stringify(httpErrors.slice(0, 10)))
  console.log('OMNI_E2E_OK')
} catch (e) {
  exitCode = 1
  console.error('OMNI_E2E_FAILED:', String(e).slice(0, 500))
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
