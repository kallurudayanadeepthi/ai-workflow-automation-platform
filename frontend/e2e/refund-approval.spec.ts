// Golden path 1: an agent asks for a refund, a supervisor approves it, and the
// same order is never refunded twice, even when two runs wait for approval.

import { expect, test } from '@playwright/test'

import { nav, previewExample, signInAs, switchUser } from './helpers.ts'

test('refund waits for a supervisor and is paid only once', async ({ page }) => {
  await signInAs(page, 'Asha')

  // Asha previews the plan, then runs exactly that plan, twice.
  for (let i = 0; i < 2; i++) {
    await previewExample(page, 'Damaged laptop refund')
    await expect(page.getByRole('heading', { name: 'Plan ready: check it, then run it' })).toBeVisible()
    await page.getByRole('button', { name: 'Run this plan' }).click()

    await expect(page).toHaveURL(/#\/runs\/.+/)
    await expect(page.getByRole('heading', { name: /Waiting for a human decision on step/ })).toBeVisible()
    // An agent cannot approve: the page says who must decide.
    await expect(page.getByText('A reviewer with approval rights must decide.')).toBeVisible()
  }
  await expect(nav(page).getByRole('link', { name: 'Approvals' })).toHaveCount(0)

  // Vikram, a supervisor: the same run page now offers him the decision.
  await switchUser(page, 'Vikram (support supervisor)', 'Support supervisor')
  await expect(page.getByRole('link', { name: 'Review it in Approvals →' })).toBeVisible()
  await nav(page).getByRole('link', { name: 'Approvals' }).click()
  const waiting = page.locator('article.approval-card.pending')
  await expect(waiting).toHaveCount(2)
  await expect(waiting.first()).toContainText('Requested by agent.asha')

  // First approval: the refund is issued and the run completes.
  await waiting.first().getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText(/Approved\. The run is now completed\./)).toBeVisible()
  await expect(waiting).toHaveCount(1)

  // Second approval for the same order: the tool refuses a second refund, so the run fails.
  await waiting.first().getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText(/Approved\. The run is now failed\./)).toBeVisible()
  await expect(waiting).toHaveCount(0)

  // The failed run explains why: the order was already refunded.
  await page.getByRole('link', { name: 'Open the run' }).last().click()
  await expect(page.getByRole('heading', { name: 'The run stopped because a step failed' })).toBeVisible()
  await expect(page.locator('.banner.bad')).toContainText(/already/i)
})
