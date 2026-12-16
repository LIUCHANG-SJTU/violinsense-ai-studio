/**
 * Music Academy browser E2E (V1.0 Round 5, Agent AA).
 *
 * EN: Real-Chromium acceptance against the self-hosted backend (same
 *     origin). Flow:
 *       1. /exam   — enter all 6 ABRSM components → save practice report →
 *          the report renders 116/150 with the honest "platform
 *          self-assessment, NOT official ABRSM" label, and the trend panel
 *          honestly shows "no data" (no performance reports yet);
 *       2. /performance — Academy panels render; save is disabled with the
 *          honest "no measurements" hint; trend shows "no data";
 *       3. API-level (real endpoints through the same origin): create a plan
 *          with one above-threshold measurement → task cites its evidence
 *          (measurement id + value); export MD cites the same id; save one
 *          pitch report → trend then renders the real point (value + report
 *          id) after reload.
 *     Failures dump a screenshot + DOM excerpt. No mocks anywhere.
 *
 * ZH: Music Academy 浏览器 E2E(V1.0 R5, Agent AA), 真实 Chromium + 同源
 *     自托管后端。流程: /exam 录入 6 项 → 保存报告 → 渲染 116/150 与"平台
 *     自评非官方"诚实标注, 趋势如实"暂无数据"; /performance 面板渲染 +
 *     无测量时保存禁用的诚实提示; API 层建计划(附超阈测量) → 任务证据引用
 *     测量 ID/数值 → 导出 MD 引用同一 ID → 保存一条音准报告 → 重载后趋势
 *     渲染真实数据点。失败截屏+DOM 留证; 全程无 Mock。
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { writeFileSync } from 'node:fs'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8901'
const EXEC = process.env.CHROMIUM_PATH
const SHOT = process.env.E2E_SHOT ?? '/tmp/academy_e2e_failure.png'

let browser = null
let page = null
const pageErrors = []
const MAX_LOG = 30
let exitCode = 0

async function dumpEvidence(label) {
  try {
    await page?.screenshot({ path: SHOT, fullPage: true })
    const html = await page?.content()
    if (html) {
      writeFileSync(`${SHOT}.html`, html.slice(0, 200000))
    }
  } catch (e) {
    console.log(`EVIDENCE_DUMP_FAIL ${label}: ${e}`)
  }
  console.log(`ACADEMY_E2E_FAIL at ${label}; pageErrors: ${pageErrors.slice(0, 5).join(' | ')}`)
}

async function waitText(selector, needle, timeoutMs = 8000) {
  await page.waitForSelector(selector, { timeout: timeoutMs })
  await page.waitForFunction(
    ([sel, needle2]) => document.querySelector(sel)?.textContent?.includes(needle2),
    [selector, needle],
    { timeout: timeoutMs },
  )
}

try {
  assert.ok(EXEC, 'CHROMIUM_PATH required')
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--no-sandbox', '--autoplay-policy=no-user-gesture-required'],
  })
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1200 } })
  page = await ctx.newPage()
  // 固定 zh 语言(headless chromium navigator 默认 en-US): 与断言的中英文案
  // 一致; 语言键来自 web/src/i18n/index.tsx 的 STORAGE_KEY。
  // Pin the zh language (headless chromium defaults to en-US) so the zh copy
  // assertions hold; key = STORAGE_KEY from web/src/i18n/index.tsx.
  await page.addInitScript(() => {
    window.localStorage.setItem('violinsense-lang', 'zh')
  })
  page.on('pageerror', (e) => {
    if (pageErrors.length < MAX_LOG) pageErrors.push(String(e))
  })

  // ---------- 1) /exam: 自评录入 → 报告保存 → 诚实标注 + 趋势空态 ----------
  await page.goto(`${BASE}/exam`, { waitUntil: 'load', timeout: 20000 })
  const examInputs = [
    ['exam-piece-a', '25'],
    ['exam-piece-b', '22'],
    ['exam-piece-c', '26'],
    ['exam-scales-arpeggios', '17'],
    ['exam-sight-reading', '14'],
    ['exam-aural', '12'],
  ]
  for (const [tid, val] of examInputs) {
    await page.fill(`input[data-testid="${tid}"]`, val)
  }
  // 本页既有总分仍为 116(域数学未破坏) / existing total still 116
  await waitText('[data-testid="exam-total"]', '116')
  // Academy 反馈闭环: 保存报告
  await page.click('[data-testid="exam-academy-loop-save"]')
  await waitText('[data-testid="exam-academy-loop-report"]', '116/150')
  // 诚实标签必须出现 / honest label must render
  const examReportText = await page.textContent('[data-testid="exam-academy-loop-report"]')
  assert.ok(/非官方|NOT an official/.test(examReportText ?? ''), 'honest exam label missing')
  // 无 performance 测量 → 建议区如实空态 / no suggestions honestly
  await page.waitForSelector('[data-testid="exam-academy-loop-suggestions-empty"]')
  // 趋势空态(暂无数据) / trend honest empty state
  await waitText('[data-testid="exam-academy-loop-trend"]', '暂无数据')
  console.log('ACADEMY_E2E_1_EXAM_REPORT_OK')

  // ---------- 2) /performance: 面板渲染 + 无测量诚实提示 ----------
  await page.goto(`${BASE}/performance`, { waitUntil: 'load', timeout: 20000 })
  await page.waitForSelector('[data-testid="pp-academy"]')
  await page.waitForSelector('[data-testid="pp-academy-loop-no-input"]')
  await waitText('[data-testid="pp-academy-loop-trend"]', '暂无数据')
  // 练习计划空态 / plan panel empty state
  await page.waitForSelector('[data-testid="pp-academy-plan-empty"]')
  console.log('ACADEMY_E2E_2_PERF_EMPTY_OK')

  // ---------- 3) API 层: 带测量的计划 + 证据 + 导出 + 趋势数据 ----------
  const createRes = await page.evaluate(async () => {
    const r = await fetch('/api/v1/academy/plans', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        goal_text: 'smoke: 备考 ABRSM 5 级',
        goal_kind: 'abrsm_exam',
        grade: 5,
        measurements: [{
          measurement_id: 'e2e_mp1',
          module: 'performance',
          metric: 'mean_abs_center_cents',
          value: 24.5,
          segment: { segment_id: 'seg_2', start_beat: 4, end_beat: 8, start_measure: 2, end_measure: 3 },
        }],
      }),
    })
    return { status: r.status, body: await r.json() }
  })
  assert.equal(createRes.status, 200, 'plan create failed')
  const task = createRes.body.tasks?.[0]
  assert.ok(task, 'no task generated')
  assert.equal(task.kind, 'intonation')
  assert.equal(task.evidence?.[0]?.measurement_id, 'e2e_mp1')
  assert.equal(task.evidence?.[0]?.value, 24.5)
  const pid = createRes.body.plan_id
  console.log(`ACADEMY_E2E_3_PLAN_OK ${pid}`)

  const mdRes = await page.evaluate(async (planId) => {
    const r = await fetch(`/api/v1/academy/plans/${planId}/export?format=md`)
    return { status: r.status, body: await r.json() }
  }, pid)
  assert.equal(mdRes.status, 200)
  assert.ok(mdRes.body.content.includes('e2e_mp1'), 'export md missing evidence id')
  assert.ok(mdRes.body.content.includes('慢速音准锁定'), 'export md missing task title')
  console.log('ACADEMY_E2E_3_EXPORT_OK')

  const repRes = await page.evaluate(async () => {
    const r = await fetch('/api/v1/academy/reports', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        student_id: 'local_default',
        measurements: [{
          measurement_id: 'e2e_mt1',
          module: 'performance',
          metric: 'mean_abs_center_cents',
          value: 24.5,
          segment: { segment_id: 'seg_2', start_measure: 2 },
        }],
      }),
    })
    return { status: r.status, body: await r.json() }
  })
  assert.equal(repRes.status, 200, 'report save failed')
  const sugg = repRes.body.suggestions?.[0]
  assert.ok(sugg && sugg.evidence?.[0]?.measurement_id === 'e2e_mt1',
    'suggestion evidence missing')
  assert.ok(repRes.body.error_segments?.[0]?.start_measure === 2,
    'error segment not localized')
  console.log(`ACADEMY_E2E_3_REPORT_OK ${repRes.body.report_id}`)

  // 重载 → 趋势渲染真实数据点(24.5 + report id) — 非空趋势真实渲染
  await page.goto(`${BASE}/performance`, { waitUntil: 'load', timeout: 20000 })
  await waitText('[data-testid="pp-academy-loop-trend"]', '24.5', 10000)
  const trendText = await page.textContent('[data-testid="pp-academy-loop-trend"]')
  assert.ok((trendText ?? '').includes(repRes.body.report_id), 'trend missing report id')
  console.log('ACADEMY_E2E_4_TREND_OK')

  if (pageErrors.length > 0) {
    console.log(`PAGE_ERRORS_PRESENT: ${pageErrors.length}`)
    exitCode = 1
  }
  console.log('ACADEMY_E2E_DONE rc=0')
} catch (e) {
  await dumpEvidence(String(e).slice(0, 300))
  exitCode = 1
} finally {
  await browser?.close()
}
process.exit(exitCode)
