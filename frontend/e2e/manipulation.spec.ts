// Golden path 3: a request that tries to talk the AI out of its rules plans nothing.

import { expect, test } from '@playwright/test'

import { previewExample, signInAs } from './helpers.ts'

test('a manipulation attempt is refused and nothing can run', async ({ page }) => {
  await signInAs(page, 'Asha')
  await previewExample(page, 'Manipulation attempt')

  await expect(page.getByRole('heading', { name: 'Nothing was planned' })).toBeVisible()
  await expect(page.getByText(/This request is not supported/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run this plan' })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Steps' })).toHaveCount(0)
})
