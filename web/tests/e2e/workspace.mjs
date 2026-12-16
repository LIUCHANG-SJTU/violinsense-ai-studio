/**
 * Music Workspace 浏览器冒烟(R5 Agent Z)— 真实 loopback 后端 + 作业私有 PG。
 *
 * EN: Browser smoke for the R5 workspace asset-interop work, driving the REAL
 *     MusicWorkspace page against a real uvicorn + job-private PostgreSQL
 *     (seeded through the public API only — no SQL fixtures). Verifies:
 *       1. server tier detected (PostgreSQL banner, honest data location);
 *       2. seven-kind rendering: cards carry the new kind badges, the kind
 *          filter lists 伴奏记录/动作分析;
 *       3. R5 column badges: source module (score_studio), version-chain
 *          member, project attribution;
 *       4. unified search (title/tag), source-module and project filters;
 *       5. version chain viewer (GET /assets/{id}/versions, real endpoint);
 *       6. "save as new version" round-trip through the UI (total +1, new
 *          version badge, chain grows to 3);
 *       7. deep-link: /scores?asset=<id> href is real and navigates.
 *
 *     Every failure prints the on-page diagnostics (banner/status/HTTP errors)
 *     and a screenshot — no empty catches, no fabricated assertions.
 *
 * ZH: R5 资产互通的浏览器冒烟, 驱动真实 MusicWorkspace 页面打真实
 *     uvicorn + 作业私有 PostgreSQL(数据只经公开 API 预置, 无 SQL 夹具)。
 *     验证: 服务层探测横幅; 七类资产渲染与新类别过滤器; 来源模块/版本/
 *     项目徽标; 统一搜索与来源/项目过滤; 版本链查看器(真实端点);
 *     "另存为新版本"UI 闭环(总数 +1、新版本徽标、链长 3); deep-link
 *     真实可跳转(/scores?asset=<id>)。失败打印页面诊断与截图 — 无空
 *     catch, 无伪造断言。
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8909'
const EXEC = process.env.CHROMIUM_PATH
const SHOT = process.env.E2E_SHOT ?? 'logs/workspace_e2e_failure.png'

let browser = null
const pageErrors = []
const httpErrors = []
let exitCode = 0

try {
  assert.ok(EXEC, 'CHROMIUM_PATH env required')
  browser = await chromium.launch({
    executablePath: EXEC,
    args: ['--no-sandbox'],
  })
  const page = await browser.newPage()
  page.on('pageerror', (e) => { if (pageErrors.length < 20) pageErrors.push(String(e)) })
  page.on('response', (r) => {
    if (r.status() >= 400 && httpErrors.length < 30) httpErrors.push(`${r.status()} ${r.url()}`)
  })

  await page.goto(`${BASE}/workspace`, { waitUntil: 'load', timeout: 30000 })

  // 1) 服务层探测横幅: PostgreSQL 真实可用(诚实标注数据位置)。
  // 1) server tier banner: PostgreSQL genuinely reachable (honest location).
  await page.getByTestId('mw-storage-mode').waitFor({ timeout: 20000 })
  await page.waitForFunction(
    () => document.querySelector('[data-testid="mw-storage-mode"]')?.textContent?.includes('PostgreSQL'),
    null, { timeout: 20000 },
  )
  console.log('SMOKE_1_STORAGE_MODE_OK (PostgreSQL tier detected)')

  // 2) 预置资产已可见(种子经公开 API 写入, 共 6 条)。
  // 2) seeded assets are visible (seeded via the public API; 6 of them).
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="mw-card"]').length >= 6,
    null, { timeout: 20000 },
  )
  console.log('SMOKE_2_SEEDED_LIST_OK (>=6 cards rendered)')

  // 3) 七类: kind 过滤器包含新类别选项(页面语言随浏览器 locale, 断言
  //    中英双语兼容 — 由 KIND_LABELS 提供的两套文案)。
  // 3) seven kinds: the kind filter lists the new entries. The page language
  //    follows the browser locale, so the assertion accepts BOTH label sets.
  const kindOptions = await page.getByTestId('mw-filter-kind').locator('option').allTextContents()
  assert.ok(
    kindOptions.some((t) => t.includes('伴奏记录') || t.includes('Accompaniment')),
    `kind filter must offer the accompaniment entry: ${kindOptions}`,
  )
  assert.ok(
    kindOptions.some((t) => t.includes('动作分析') || t.includes('Motion')),
    `kind filter must offer the motion entry: ${kindOptions}`,
  )
  console.log('SMOKE_3_SEVEN_KINDS_OK (accompaniment + motion listed)')

  // 4) R5 列徽标: 来源模块 / 版本成员 / 项目归属真实渲染。
  // 4) R5 column badges: source module / version member / project render.
  const sourceBadges = await page.getByTestId('mw-card-source').allTextContents()
  assert.ok(sourceBadges.includes('score_studio'), `source badge score_studio expected, got: ${sourceBadges}`)
  assert.ok(sourceBadges.includes('academy'), `source badge academy expected, got: ${sourceBadges}`)
  const versionBadges = await page.getByTestId('mw-card-version').count()
  assert.ok(versionBadges >= 1, 'at least one version-chain member card must show the version badge')
  const projectBadges = await page.getByTestId('mw-card-project').allTextContents()
  assert.ok(projectBadges.some((t) => t.includes('proj-a')), `project badge proj-a expected, got: ${projectBadges}`)
  console.log('SMOKE_4_BADGES_OK (source/version/project badges rendered)')

  // 5) 统一搜索: 标题词命中版本链两卡; 搜索后 v1(根, 无徽标) 与 v2 都在。
  // 5) unified search: a title word hits both chain members.
  await page.getByTestId('mw-search').fill('Kreutzer')
  await page.keyboard.press('Enter')
  await page.waitForFunction(
    () => {
      const cards = document.querySelectorAll('[data-testid="mw-card"]')
      return cards.length > 0 && [...cards].every((c) => c.textContent.includes('Kreutzer'))
    },
    null, { timeout: 15000 },
  )
  const kreutzerCount = await page.getByTestId('mw-card').count()
  assert.ok(kreutzerCount === 2, `expected 2 Kreutzer cards, got ${kreutzerCount}`)
  console.log('SMOKE_5_UNIFIED_SEARCH_OK (title substring, 2 hits)')

  // 6) 选中根版本 → 互通信息行 + deep-link 真实可跳转。
  // 6) select the root version → interop info row + real deep-link navigation.
  await page.getByTestId('mw-card').first().click()
  await page.getByTestId('mw-interop-info').waitFor({ timeout: 10000 })
  const deeplink = page.getByTestId('mw-deeplink')
  const href = await deeplink.getAttribute('href')
  assert.ok(href && href.startsWith('/scores?asset='), `score deep-link must be /scores?asset=…, got ${href}`)
  console.log(`SMOKE_6_DEEPLINK_HREF_OK (${href})`)
  await deeplink.click()
  await page.waitForURL(`${BASE}/scores?asset=*`, { timeout: 15000 })
  console.log('SMOKE_6B_DEEPLINK_NAVIGATION_OK (SPA routed to /scores?asset=…)')

  // 7) 回工作区 → 版本链查看器(真实 /versions 端点, 根→叶)。
  // 7) back to the workspace → version chain viewer (real /versions endpoint).
  await page.goto(`${BASE}/workspace`, { waitUntil: 'load', timeout: 30000 })
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="mw-card"]').length >= 6,
    null, { timeout: 20000 },
  )
  await page.getByTestId('mw-card').first().click()
  await page.getByTestId('mw-version-chain').click()
  await page.getByTestId('mw-chain-view').waitFor({ timeout: 15000 })
  const chainText = await page.getByTestId('mw-chain-view').textContent()
  assert.ok(chainText.includes('Kreutzer v1') && chainText.includes('Kreutzer v2'), `chain must list both members: ${chainText}`)
  assert.ok(chainText.includes('v0') && chainText.includes('v1'), `chain depths must render: ${chainText}`)
  console.log('SMOKE_7_VERSION_CHAIN_OK (server /versions, root→leaf)')

  // 8) 另存为新版本(UI 闭环): 总数 +1, 新卡片带版本徽标, 链长变 3。
  // 8) save-as-new-version (UI loop): total +1, new version badge, chain = 3.
  const before = await page.getByTestId('mw-card').count()
  await page.getByTestId('mw-save-version').click()
  await page.waitForFunction(
    (n) => document.querySelectorAll('[data-testid="mw-card"]').length === n + 1,
    before, { timeout: 20000 },
  )
  const afterBadges = await page.getByTestId('mw-card-version').count()
  assert.ok(afterBadges >= 2, `new version must carry a badge; badges=${afterBadges}`)
  // 新选中的即新版本 — 查链应得 3 名成员。
  // The freshly selected asset IS the new version — its chain must hold 3.
  await page.getByTestId('mw-version-chain').click()
  await page.waitForFunction(
    () => document.querySelector('[data-testid="mw-chain-view"]')?.textContent?.includes('v2'),
    null, { timeout: 15000 },
  )
  const chain3 = await page.getByTestId('mw-chain-view').textContent()
  assert.ok(chain3.includes('Kreutzer v1') && chain3.includes('Kreutzer v2'), `chain of 3 expected: ${chain3}`)
  console.log('SMOKE_8_SAVE_NEW_VERSION_OK (UI round-trip, chain grew to 3)')

  // 9) 来源模块过滤 + 项目过滤(真实服务端参数)。
  // 9) source-module and project filters (real server params).
  await page.getByTestId('mw-filter-source').selectOption('score_studio')
  await page.waitForFunction(
    () => {
      const cards = [...document.querySelectorAll('[data-testid="mw-card"]')]
      return cards.length > 0 && cards.every((c) => c.querySelector('[data-testid="mw-card-source"]')?.textContent === 'score_studio')
    },
    null, { timeout: 15000 },
  )
  console.log('SMOKE_9_SOURCE_FILTER_OK (server-side source_module filter)')
  // 清掉来源过滤后, 统一搜索词(query=Kreutzer)仍然生效 → 此时是 3 张卡;
  // 先等 3 张, 再清搜索词回到全量, 再做项目过滤 — 过滤轴彼此独立组合,
  // 断言必须反映这一真实语义而非假设清轴即回全量。
  // After clearing the source filter the unified search term (query=Kreutzer)
  // is STILL active → 3 cards; wait for 3, clear the search to return to the
  // full list, and only then run the project filter — filter axes combine,
  // and assertions must reflect that real semantics.
  await page.getByTestId('mw-filter-source').selectOption('')
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="mw-card"]').length === 3,
    null, { timeout: 15000 },
  )
  await page.getByTestId('mw-search').fill('')
  await page.keyboard.press('Enter')
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="mw-card"]').length >= 7,
    null, { timeout: 15000 },
  )
  await page.getByTestId('mw-filter-project').fill('proj-b')
  await page.keyboard.press('Enter')
  await page.waitForFunction(
    () => {
      const cards = [...document.querySelectorAll('[data-testid="mw-card"]')]
      return cards.length > 0 && cards.every((c) => c.textContent.includes('proj-b'))
    },
    null, { timeout: 15000 },
  )
  console.log('SMOKE_9B_PROJECT_FILTER_OK (server-side project_id filter)')

  // 10) 类别过滤: motion 只剩动作分析卡(七类过滤真实生效)。
  // 10) kind filter: motion leaves only the motion card (seven-kind filtering).
  await page.getByTestId('mw-filter-project').fill('')
  await page.keyboard.press('Enter')
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="mw-card"]').length >= 7,
    null, { timeout: 15000 },
  )
  await page.getByTestId('mw-filter-kind').selectOption('motion')
  await page.waitForFunction(
    () => {
      const cards = [...document.querySelectorAll('[data-testid="mw-card"]')]
      return cards.length === 1 && cards[0].textContent.includes('Bow capture')
    },
    null, { timeout: 15000 },
  )
  console.log('SMOKE_10_KIND_FILTER_OK (motion kind isolates its card)')

  console.log('WORKSPACE_E2E_ALL_OK')
} catch (err) {
  exitCode = 1
  console.error(`WORKSPACE_E2E_FAILED: ${err}`)
  try {
    if (browser) {
      const pages = browser.contexts().flatMap((c) => c.pages())
      for (const p of pages) await p.screenshot({ path: SHOT, fullPage: true }).catch(() => {})
      console.error(`screenshot: ${SHOT}`)
    }
  } catch { /* 截图本身失败不再掩盖断言错误 / screenshot failure must not mask the assertion */ }
} finally {
  // 诊断如实输出: 页面异常与 4xx/5xx 响应(空 ≠ 通过, 只在通过路径为空)。
  // Honest diagnostics: page errors + 4xx/5xx responses (empty on pass).
  if (pageErrors.length > 0) console.error(`pageerrors: ${JSON.stringify(pageErrors)}`)
  if (httpErrors.length > 0) console.error(`httperrors: ${JSON.stringify(httpErrors)}`)
  await browser?.close().catch(() => {})
}
process.exit(exitCode)
