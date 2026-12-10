// Takes the documentation screenshots of the refund use case (support agent and
// supervisor), in the order of the README's demo.
// Run with `npm run screenshots` (real model) — see playwright.screenshots.config.ts.

import path from 'node:path'

import { expect, test, type Page } from '@playwright/test'

import { nav, previewExample, signInAs, switchUser } from '../e2e/helpers.ts'

const API_URL = 'http://127.0.0.1:8100'
const SCRIPTED = process.env.SCREENSHOTS_LLM === 'scripted'
const OUT = SCRIPTED ? path.resolve('test-results/screenshots') : path.resolve('../docs/images')
const PAUSE_MS = SCRIPTED ? 0 : 30_000 // Groq free tier: about 4,000 tokens per request, 8,000 a minute

let lastAiRequest = 0

// Preview an example, first waiting so the model's per-minute token limit is never hit.
async function previewPaced(page: Page, example: string) {
  const wait = lastAiRequest + PAUSE_MS - Date.now()
  if (wait > 0) await page.waitForTimeout(wait)
  await previewExample(page, example)
  lastAiRequest = Date.now()
}

async function shot(page: Page, name: string, fullPage = false) {
  await page.mouse.move(0, 0) // no hover highlights
  await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage, animations: 'disabled' })
}

test('documentation screenshots', async ({ page, request }) => {
  // Never put pictures of the fixed demo script into the docs.
  const health = await (await request.get(`${API_URL}/health`)).json()
  expect(health.llm === 'scripted-demo-model', `model: ${health.llm}`).toBe(SCRIPTED)

  await test.step('sign-in', async () => {
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Choose a demo user' })).toBeVisible()
    await shot(page, '01-sign-in')
  })

  await test.step('refund: plan preview', async () => {
    await signInAs(page, 'Asha')
    await previewPaced(page, 'Damaged laptop refund')
    await expect(page.getByRole('heading', { name: 'Plan ready: check it, then run it' })).toBeVisible()
    await shot(page, '02-plan-preview', true)
  })

  await test.step('refund: waiting for approval', async () => {
    await page.getByRole('button', { name: 'Run this plan' }).click()
    await expect(page.getByRole('heading', { name: /Waiting for a human decision/ })).toBeVisible()
    await shot(page, '03-waiting-for-approval')
  })

  await test.step('approvals inbox', async () => {
    await switchUser(page, 'Vikram (support supervisor)', 'Support supervisor')
    await nav(page).getByRole('link', { name: 'Approvals' }).click()
    const card = page.locator('article.approval-card.pending')
    await expect(card).toHaveCount(1)
    await card.getByLabel(/Comment/).fill('Photos confirm the damage')
    await shot(page, '04-approvals', true)
  })

  await test.step('refund: completed run with audit timeline', async () => {
    await page.getByRole('button', { name: 'Approve' }).click()
    await page.getByRole('link', { name: 'Open the run' }).click()
    await expect(page.getByRole('heading', { name: 'Result' })).toBeVisible()
    await shot(page, '05-run-completed', true)
  })
})
