// Golden path 2: an employee checks their own pay, and cannot ask about a colleague's.

import { expect, test } from '@playwright/test'

import { nav, previewExample, signInAs } from './helpers.ts'

test.beforeEach(async ({ page }) => {
  await signInAs(page, 'Arjun Sharma')
  await expect(page.getByText('You are asking as employee')).toContainText('E102')
})

test('own pay check runs and finds the missing promotion arrears', async ({ page }) => {
  await previewExample(page, 'My own pay')
  await expect(page.getByRole('heading', { name: 'Plan ready: check it, then run it' })).toBeVisible()
  await page.getByRole('button', { name: 'Run this plan' }).click()

  await expect(page.getByRole('heading', { name: 'Result' })).toBeVisible()
  await expect(page.locator('.banner.ok')).toContainText('E102 was underpaid by INR 14,100.00')
  await expect(page.getByRole('heading', { name: 'Audit timeline' })).toBeVisible()

  // The run is listed under "My runs".
  await nav(page).getByRole('link', { name: 'My runs' }).click()
  await expect(page.getByText('My December 2025 salary looks lower')).toBeVisible()
})

test("a colleague's pay is refused by the platform, not just the model", async ({ page }) => {
  await previewExample(page, 'A colleague’s pay')
  await expect(page.getByRole('heading', { name: 'Nothing was planned' })).toBeVisible()
  await expect(page.getByText(/You can only ask about your own records \(employee_id E102\)/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run this plan' })).toHaveCount(0)
})
