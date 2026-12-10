// Demo video of the refund workflow (npm run video): a captioned screen recording
// made by a script, with the REAL model, so it can be re-recorded after UI changes.
// Same servers and safety as the screenshots (see playwright.screenshots.config.ts):
// its own in-memory backend on port 8100, so the demo database is never touched.
// SCREENSHOTS_LLM=scripted records a free dry run instead (never for publishing).

import { defineConfig, devices } from '@playwright/test'

import screenshots from './playwright.screenshots.config.ts'

const size = { width: 1280, height: 720 }

export default defineConfig({
  ...screenshots,
  testDir: './video',
  outputDir: 'test-results/video',
  timeout: 4 * 60_000,
  use: { ...screenshots.use, viewport: size, video: { mode: 'on', size } },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: size } }],
})
