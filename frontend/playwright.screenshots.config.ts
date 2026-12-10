// Screenshots for the documentation (npm run screenshots): docs/images/*.png.
//
// Like the browser tests, this starts its own backend (port 8100, in-memory storage,
// so the demo database is never touched) and dashboard (port 5180). Unlike them it
// uses the REAL model by default: the pictures show what the platform really does,
// including the model's name, time and token counts. The Groq key is read by the
// backend from backend/.env as usual. One AI request (about 4,000 tokens); the
// script paces requests 30 s apart if more are added (free tier: 8,000 tokens a minute).
//
// SCREENSHOTS_LLM=scripted runs the same script for free with the fixed demo
// answers (to check the script itself); those pictures go to test-results/screenshots/
// and never to docs/, because they would show a fake model.

import { defineConfig, devices } from '@playwright/test'

const API_PORT = 8100
const WEB_PORT = 5180
const API_URL = `http://127.0.0.1:${API_PORT}`
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`
const scripted = process.env.SCREENSHOTS_LLM === 'scripted'

export default defineConfig({
  testDir: './screenshots',
  workers: 1,
  retries: 0,
  timeout: 5 * 60_000, // real model calls and the pauses between them
  expect: { timeout: 60_000 },
  reporter: 'list',
  use: {
    baseURL: WEB_URL,
    viewport: { width: 1280, height: 860 },
    colorScheme: 'light',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 860 } } }],
  webServer: [
    {
      command: `${process.env.E2E_PYTHON ?? 'python'} run.py`,
      cwd: '../backend',
      url: `${API_URL}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        PORT: String(API_PORT),
        RELOAD: '0',
        LLM_MODE: scripted ? 'scripted' : 'groq',
        DATABASE_URL: '', // in-memory: the demo database is not touched
        ENTERPRISE_API_BASE_URL: API_URL,
        CORS_ORIGINS: WEB_URL,
      },
    },
    {
      command: `npm run dev -- --port ${WEB_PORT} --strictPort --host 127.0.0.1 --bypass-lock`,
      url: WEB_URL,
      reuseExistingServer: false,
      timeout: 60_000,
      env: { VITE_API_BASE_URL: API_URL },
    },
  ],
})
