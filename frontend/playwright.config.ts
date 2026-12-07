import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  retries: 0,
  use: {
    baseURL: process.env.KL_E2E_URL || 'http://localhost:5173',
    channel: process.env.KL_BROWSER_CHANNEL || undefined,
    viewport: { width: 1440, height: 900 },
    colorScheme: 'light',
    locale: 'zh-CN',
  },
})
