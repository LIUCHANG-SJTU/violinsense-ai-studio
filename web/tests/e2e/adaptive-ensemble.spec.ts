/**
 * Adaptive Ensemble 浏览器 E2E(V0.5-E Round 3 Task 1)。
 * 真实后端(loopback uvicorn)+ 真实 WS + 真实采样接口 + 真实 WebAudio
 * 引擎运行时断言。无头环境下扬声器输出不可测 — 以引擎声部计数/
 * 事件计数/状态机为准(PCM 已由后端测试验证非静音)。
 */
import { test, expect, chromium } from '@playwright/test'

const EXEC = process.env.CHROMIUM_PATH
const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8901'

test.describe.configure({ mode: 'serial' })

test('adaptive ensemble browser loop', async () => {
  const browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox'],
  })
  const page = await browser.newPage()
  await page.goto(BASE)
  await expect(page.getByTestId('adaptive-ensemble-panel')).toBeVisible()

  await page.getByTestId('ae-start').click()
  // AudioContext running + WS ready(有限等待)
  await expect(page.getByTestId('ae-engine-state'))
    .toContainText('ready', { timeout: 20000 })
  await expect(page.getByTestId('ae-ws-state')).toContainText('ready', { timeout: 20000 })

  // Demo 全程推进: committed 到 7(10 音小提琴), 伴奏 9 音进入引擎
  await expect.poll(async () => {
    return page.evaluate(() => {
      const el = document.querySelector('[data-testid="ae-state"]')
      return el?.textContent ?? ''
    })
  }, { timeout: 25000 }).toContain('7')

  const counts = await page.evaluate(() => {
    const e = (window as unknown as { __aeEngine?: { eventCount: number; activeVoiceCount: number } }).__aeEngine
    return e ? { ev: e.eventCount, active: e.activeVoiceCount } : null
  })
  expect(counts).not.toBeNull()
  expect(counts!.ev).toBeGreaterThanOrEqual(9)      // 9 伴奏音符全部进入引擎
  await page.waitForTimeout(1200)                    // 尾音 DRAINING
  const after = await page.evaluate(() => {
    const e = (window as unknown as { __aeEngine?: { activeVoiceCount: number } }).__aeEngine
    return e?.activeVoiceCount ?? -1
  })
  expect(after).toBe(0)                              // 结束后零残留

  // 用户停止(旧 epoch/在途采样不得再发声 — 引擎 generation 拦截)
  await page.getByTestId('ae-start').click()          // 连续两次开始(竞态)
  await page.waitForTimeout(800)
  await page.getByTestId('ae-stop').click()
  await page.waitForTimeout(500)
  const postStop = await page.evaluate(() => {
    const e = (window as unknown as { __aeEngine?: { activeVoiceCount: number; state: string } }).__aeEngine
    return { active: e?.activeVoiceCount ?? -1, state: e?.state ?? '?' }
  })
  expect(postStop.active).toBe(0)
  await browser.close()
})
