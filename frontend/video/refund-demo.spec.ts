// Records the refund demo video: an agent's request, the AI's plan, the pause before
// money moves, a supervisor's approval and the audit trail. Captions explain each
// step, so the video works without sound. Run with `npm run video`.

import { expect, test, type Locator, type Page } from '@playwright/test'

import { nav, switchUser } from '../e2e/helpers.ts'

const REQUEST = 'My laptop arrived damaged. I purchased it 10 days ago and want a refund.'

// Captions and a visible mouse pointer (screen recordings do not show the real one).
function overlays() {
  const install = () => {
    const style = document.createElement('style')
    style.textContent = `
      #demo-caption { position: fixed; left: 50%; bottom: 28px; transform: translateX(-50%); z-index: 99999;
        max-width: 960px; padding: 14px 24px; border-radius: 12px; background: rgba(17, 24, 39, 0.92);
        color: #fff; font: 500 21px/1.4 system-ui, sans-serif; text-align: center; transition: opacity .3s;
        box-shadow: 0 8px 30px rgba(0,0,0,.25); pointer-events: none; }
      #demo-caption:empty { opacity: 0; }
      #demo-card { position: fixed; inset: 0; z-index: 100000; display: flex; flex-direction: column;
        align-items: center; justify-content: center; gap: 18px; background: #111827; color: #fff;
        font-family: system-ui, sans-serif; text-align: center; transition: opacity .5s; pointer-events: none; }
      #demo-card[hidden] { display: flex; opacity: 0; }
      #demo-card h1 { font-size: 44px; margin: 0; color: #fff; } #demo-card p { font-size: 24px; margin: 0; color: #cbd5e1; max-width: 900px; }
      #demo-pointer { position: fixed; z-index: 99998; width: 22px; height: 22px; margin: -11px 0 0 -11px;
        border-radius: 50%; background: rgba(59, 91, 219, .35); border: 2px solid #3b5bdb; pointer-events: none;
        transition: transform .1s; }
      #demo-pointer.down { transform: scale(.7); }`
    document.head.append(style)
    const caption = Object.assign(document.createElement('div'), { id: 'demo-caption' })
    const card = Object.assign(document.createElement('div'), { id: 'demo-card', hidden: true })
    const pointer = Object.assign(document.createElement('div'), { id: 'demo-pointer' })
    document.body.append(caption, card, pointer)
    addEventListener('mousemove', (e) => { pointer.style.left = `${e.clientX}px`; pointer.style.top = `${e.clientY}px` })
    addEventListener('mousedown', () => pointer.classList.add('down'))
    addEventListener('mouseup', () => pointer.classList.remove('down'))
  }
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', install)
  else install()
}

async function caption(page: Page, text: string, readMs = 0) {
  await page.evaluate((t) => { document.getElementById('demo-caption')!.textContent = t }, text)
  if (readMs) await page.waitForTimeout(readMs)
}

async function card(page: Page, title: string, lines: string[], showMs: number) {
  await page.evaluate(
    ({ title, lines }) => {
      const el = document.getElementById('demo-card')!
      el.innerHTML = `<h1>${title}</h1>` + lines.map((l) => `<p>${l}</p>`).join('')
      el.hidden = false
    },
    { title, lines },
  )
  await page.waitForTimeout(showMs)
  await page.evaluate(() => { document.getElementById('demo-card')!.hidden = true })
  await page.waitForTimeout(600)
}

// Move the visible pointer to an element like a person would, then click it.
async function click(page: Page, target: Locator) {
  await target.scrollIntoViewIfNeeded()
  const box = (await target.boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 25 })
  await page.waitForTimeout(350)
  await target.click()
}

async function scrollTo(page: Page, target: Locator, block: 'start' | 'center' = 'start') {
  await target.evaluate((el, b) => el.scrollIntoView({ behavior: 'smooth', block: b }), block)
  await page.waitForTimeout(1300)
}

async function scrollBy(page: Page, pixels: number) {
  await page.evaluate((y) => window.scrollBy({ top: y, behavior: 'smooth' }), pixels)
  await page.waitForTimeout(1300)
}

test('refund demo video', async ({ page }) => {
  await page.addInitScript(overlays)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Choose a demo user' })).toBeVisible()

  await card(page, 'AI Workflow Platform', [
    'A support agent asks for a refund in plain English.',
    'The AI plans the work. The application checks it, runs it, and waits for a supervisor before any money moves.',
  ], 6000)

  // 1. The agent's request
  await caption(page, 'Asha is a support agent. Each demo user has one role, checked by the server on every request.', 3500)
  await click(page, page.getByRole('button', { name: /^Asha/ }))
  await expect(page.getByRole('heading', { name: 'New request' })).toBeVisible()

  await caption(page, 'A customer (C001) wrote in about a damaged laptop. Asha types the request in plain English.')
  await click(page, page.getByLabel('What do you need?'))
  await page.getByLabel('What do you need?').pressSequentially(REQUEST, { delay: 35 })
  await click(page, page.getByLabel('Customer open on your screen'))
  await page.getByLabel('Customer open on your screen').pressSequentially('C001', { delay: 120 })
  await page.waitForTimeout(800)

  // 2. The AI plans; nothing runs
  await caption(page, 'Preview plan: the AI reads the request and proposes a plan. Nothing runs yet.')
  await click(page, page.getByRole('button', { name: 'Preview plan' }))
  await expect(page.getByRole('heading', { name: 'Plan ready: check it, then run it' })).toBeVisible()
  await scrollTo(page, page.getByRole('heading', { name: 'What the AI understood' }))
  await caption(page, 'What the AI understood: a refund, for a laptop, damaged on arrival, 10 days ago.', 4000)

  // The captions state these facts, so a re-recording must fail rather than show a wrong caption.
  await expect(page.getByText(/^7 steps in \d+ waves/)).toBeVisible()
  await expect(page.locator('.cost')).toContainText('planned in 1 attempt')
  await scrollTo(page, page.getByRole('heading', { name: 'Proposed plan' }))
  await caption(page, 'The plan is data, not code: 7 steps using only the tools Asha’s role may use, already checked by the validator.', 4500)
  await scrollBy(page, 420)
  await caption(page, 'Eligibility and the refund amount are worked out by business rules in code, not by the AI.', 4000)
  await scrollTo(page, page.locator('article', { hasText: 'issue_refund' }).first(), 'center')
  await caption(page, 'Issuing the refund is high risk, so it always waits for a supervisor. The AI cannot remove that, or set the amount.', 5000)
  await scrollTo(page, page.locator('.cost'), 'center')
  await caption(page, 'A real model (gpt-oss-120b on Groq): one attempt, a few seconds.', 3500)

  // 3. Run exactly the reviewed plan; it pauses before money moves
  await scrollTo(page, page.getByRole('heading', { name: 'Plan ready: check it, then run it' }), 'center')
  await caption(page, 'Run this plan runs exactly the plan Asha reviewed. The AI is not asked again.', 2500)
  await click(page, page.getByRole('button', { name: 'Run this plan' }))
  await expect(page.getByRole('heading', { name: /Waiting for a human decision/ })).toBeVisible()
  await caption(page, 'Lookups and checks ran. The refund (INR 72,000) is ready, and the run is paused before any money moves.', 5000)
  await caption(page, 'Asha cannot approve her own run: another person must decide.', 3500)

  // 4. A supervisor decides
  await caption(page, 'Vikram is a support supervisor.')
  await click(page, page.getByLabel('Signed in as'))
  await switchUser(page, 'Vikram (support supervisor)', 'Support supervisor')
  await page.waitForTimeout(1200)
  await click(page, nav(page).getByRole('link', { name: 'Approvals' }))
  const approval = page.locator('article.approval-card.pending')
  await expect(approval).toHaveCount(1)
  await caption(page, 'He sees exactly what will run: the amount, the order, the reason and the exact inputs.', 4500)
  await click(page, approval.getByLabel(/Comment/))
  await approval.getByLabel(/Comment/).pressSequentially('Photos confirm the damage.', { delay: 45 })
  await caption(page, 'Approve, and the step runs once. Reject needs a reason. Unanswered approvals expire after 24 hours.', 3000)
  await click(page, approval.getByRole('button', { name: 'Approve' }))
  await expect(page.getByText(/The run is now completed/)).toBeVisible()
  await caption(page, 'Approved. The same run continued from its saved checkpoint.', 2500)

  // 5. The record
  await click(page, page.getByRole('link', { name: 'Open the run' }))
  await expect(page.getByRole('heading', { name: 'Result' })).toBeVisible()
  await caption(page, 'The refund was issued exactly once, and the customer was emailed.', 4000)
  await scrollTo(page, page.getByRole('heading', { name: 'Steps', exact: true }))
  await caption(page, 'Every step is recorded. The “not eligible” email was skipped by a condition in the plan.', 4000)
  await scrollTo(page, page.locator('article', { hasText: 'issue_refund' }).first(), 'center')
  await caption(page, 'The approval is on record: who decided, when, and why.', 3500)
  await scrollTo(page, page.getByRole('heading', { name: 'Audit timeline' }))
  await caption(page, 'A full audit timeline, and how the plan was made: model, attempts, time and tokens.', 4500)
  await caption(page, '')

  await card(page, 'The AI decides what. The application controls how.', [
    'Validated plans · role permissions · human approval · exactly-once refunds · full audit trail',
    '24 / 24 on the evaluation set · 97% test coverage · tests and CI on every push',
    'FastAPI · LangGraph · PostgreSQL · React · Groq',
  ], 6000)
})
