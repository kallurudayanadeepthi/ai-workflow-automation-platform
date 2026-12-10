// End-to-end browser tests (npm run test:e2e): the real dashboard in a real browser,
// talking to a real backend.
//
// Playwright starts both servers on their own ports, so your normal dev servers
// (8000 and 5173) and the PostgreSQL demo data are never touched:
//   - backend  http://127.0.0.1:8100  in-memory storage, LLM_MODE=scripted (fixed demo
//                                     answers, no Groq key or tokens needed), no auto-reload
//   - frontend http://127.0.0.1:5180  Vite, pointed at that backend
// Both stop when the tests finish, so every test run starts from fresh demo data.

import { defineConfig, devices } from '@playwright/test'

const API_PORT = 8100
const WEB_PORT = 5180
const API_URL = `http://127.0.0.1:${API_PORT}`
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1, // the tests share one backend and build on each other's demo data
  retries: 0, // a retry would repeat refunds against the same backend
  forbidOnly: !!process.env.CI,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: WEB_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      // E2E_PYTHON lets you pick another interpreter, e.g. a virtualenv's python.
      command: `${process.env.E2E_PYTHON ?? 'python'} run.py`,
      cwd: '../backend',
      url: `${API_URL}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        PORT: String(API_PORT),
        RELOAD: '0',
        LLM_MODE: 'scripted',
        GROQ_API_KEY: '', // never needed here, so never loaded from backend/.env
        DATABASE_URL: '', // in-memory: the demo database is not touched
        ENTERPRISE_API_BASE_URL: API_URL, // the tools call this backend, not your dev server
        CORS_ORIGINS: WEB_URL,
      },
    },
    {
      command: `npm run dev -- --port ${WEB_PORT} --strictPort --host 127.0.0.1 --bypass-lock`, // --bypass-lock: runs beside your own dev server
      url: WEB_URL,
      reuseExistingServer: false,
      timeout: 60_000,
      env: { VITE_API_BASE_URL: API_URL },
    },
  ],
})
