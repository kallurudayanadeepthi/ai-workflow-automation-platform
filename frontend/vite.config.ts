import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/  ·  tests: https://vitest.dev/config/
export default defineConfig({
  plugins: [react()],
  test: {
    include: ['src/**/*.test.{ts,tsx}'], // e2e/ holds the Playwright browser tests (npm run test:e2e)
    environment: 'jsdom', // a simulated browser: no real browser or backend needed
    setupFiles: ['./src/test/setup.ts'],
    restoreMocks: true,
    unstubGlobals: true, // each test gets the real fetch back unless it fakes it again
  },
})
