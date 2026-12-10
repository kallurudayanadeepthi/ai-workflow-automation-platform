import { expect, type Page } from '@playwright/test'

// Demo sign-in: pick a user on the start screen (or switch users in the header).
export async function signInAs(page: Page, name: string) {
  await page.goto('/')
  await page.getByRole('button', { name: new RegExp(`^${name}`) }).click()
  await expect(page.getByRole('heading', { name: 'New request' })).toBeVisible()
}

// Switching keeps the current page; the role line in the header shows who is signed in now.
export async function switchUser(page: Page, displayName: string, role: string) {
  await page.getByLabel('Signed in as').selectOption({ label: displayName })
  await expect(page.locator('.role-line')).toContainText(role)
}

// The header's tabs. Pages can contain links with the same words ("Review it in Approvals →").
export function nav(page: Page) {
  return page.getByRole('navigation', { name: 'Main' })
}

// Fill the form from one of the example chips and preview the plan (nothing runs yet).
export async function previewExample(page: Page, example: string) {
  await nav(page).getByRole('link', { name: 'New request' }).click()
  await page.getByRole('button', { name: example, exact: true }).click()
  await page.getByRole('button', { name: 'Preview plan' }).click()
}
