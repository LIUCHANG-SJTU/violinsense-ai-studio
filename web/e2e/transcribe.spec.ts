/**
 * V0.5-A 音频转谱 E2E(Playwright)。
 *
 * 运行前提(本地环境):
 *   1. 后端可达: UV front-end VITE_API_BASE_URL 指向自托管 FastAPI,
 *      且 Basic Pitch Worker 与 PostgreSQL 在跑(scripts/integration_transcribe.sbatch
 *      是集群上的等价环境)。
 *   2. npm run dev 启动前端(或 build+preview)。
 *   3. npx playwright test web/e2e/transcribe.spec.ts
 *
 * 集群状态说明(诚实标注): SJTU 计算节点无 Chromium 运行所需系统库
 * (libnss3 等), Playwright 浏览器实测需在本地执行 — 此文件在集群上
 * 仅作为交付物, 不代表已在集群跑通。
 *
 * E2E for the audio-to-score loop. Requires a reachable self-hosted backend;
 * runs locally where Chromium system libraries are available.
 */
import { expect, test } from '@playwright/test'
import * as path from 'path'

const AUDIO_FILE = process.env.E2E_AUDIO_WAV ?? '../backend/tests/fixtures/a4_440_sine.wav'
const BACKEND_UP = process.env.E2E_BACKEND_UP === '1'

test('audio upload → task → MusicIR load → edit → export', async ({ page }) => {
  await page.goto('/scores')

  // 面板存在
  await expect(page.getByText('音频转谱 · Basic Pitch')).toBeVisible()
  await expect(page.getByText('Audio to Score · Basic Pitch')).toBeVisible()

  // 后端未配置时的诚实提示路径(默认本地无后端)
  await page.locator('input[type="file"].hidden, label:has-text("选择音频") input').first()
    .setInputFiles(path.resolve(__dirname, AUDIO_FILE))
  await page.getByRole('button', { name: /Transcribe|开始转谱/ }).click()
  if (!BACKEND_UP) {
    await expect(page.getByText(/No self-hosted backend|未连接自托管后端/)).toBeVisible()
    return // Browser-local mode: honest no-backend branch ends the test
  }

  // 真实后端路径: 等待任务终态(轮询由前端完成)
  await expect
    .poll(async () => page.getByText(/status|任务状态/).textContent(), {
      timeout: 120_000,
      intervals: [1_000, 2_000, 5_000],
    })
    .toContain('succeeded')

  // MusicIR 已载入: 五线谱 SVG 出现
  await expect(page.locator('svg').first()).toBeVisible()

  // 编辑: 选中第一个音符并删除(复用现有编辑器交互)
  const note = page.locator('svg rect[role="note"]').first()
  if (await note.count()) {
    await note.click()
    await page.getByRole('button', { name: /delete|删除/i }).first().click()
  }

  // 导出 MIDI + MusicXML
  const downloadMidi = page.waitForEvent('download')
  await page.getByRole('button', { name: /MIDI/i }).first().click()
  expect((await downloadMidi).suggestedFilename()).toMatch(/\.mid$/)

  const downloadXml = page.waitForEvent('download')
  await page.getByRole('button', { name: /MusicXML/i }).first().click()
  expect((await downloadXml).suggestedFilename()).toMatch(/\.musicxml$/)

  // 保存到曲库 + 刷新恢复
  await page.getByRole('button', { name: /Save Score|保存到曲谱库/ }).click()
  await page.reload()
  await expect(page.getByText(/Transcription/).first()).toBeVisible()
})
