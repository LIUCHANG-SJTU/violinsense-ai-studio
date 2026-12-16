import type { PlaywrightTestConfig } from '@playwright/test'

const config: PlaywrightTestConfig = {
  testDir: '.',
  timeout: 60000,
  use: { headless: true },
  workers: 1,
}
export default config
