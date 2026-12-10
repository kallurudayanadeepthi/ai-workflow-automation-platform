// New request: preview what the AI plans, then run exactly that plan.

import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { error, fakeApi, type Route } from '../test/fakeApi'
import { ME, planned, TOKENS, understanding } from '../test/fixtures'
import { renderApp, signedIn } from '../test/render'

const PREVIEW = 'POST /requests/plan'
const RUN_PREVIEW = 'POST /requests/previews/pre_0123456789abcdef/run'

async function asAsha(routes: Record<string, Route> = {}) {
  const api = fakeApi({ ...signedIn(ME.asha), ...routes })
  const view = renderApp({ token: TOKENS.asha })
  await screen.findByRole('heading', { name: 'New request' })
  return { api, ...view }
}

describe('preview, then run', () => {
  it('shows what the AI understood and the plan, and runs nothing yet', async () => {
    const { api, user } = await asAsha({ [PREVIEW]: planned() })
    await user.click(screen.getByRole('button', { name: 'Damaged laptop refund' }))
    await user.click(screen.getByRole('button', { name: 'Preview plan' }))

    expect(await screen.findByRole('heading', { name: /Plan ready/ })).toBeInTheDocument()
    expect(screen.getByText('Refund for a damaged laptop.')).toBeInTheDocument()
    expect(screen.getByText('issue_refund')).toBeInTheDocument()
    expect(screen.getByText('Needs approval')).toBeInTheDocument()
    expect(screen.getByText('Only if $s1.output.eligible is true')).toBeInTheDocument()
    expect(screen.getByText(/1 step will wait for a human decision/)).toBeInTheDocument()

    const [call] = api.calls(PREVIEW)
    expect(call.body).toEqual({
      text: 'My laptop arrived damaged. I purchased it 10 days ago and want a refund.',
      context: { customer_id: 'C001' },
    })
    expect(api.calls(RUN_PREVIEW)).toHaveLength(0)
  })

  it('runs exactly the previewed plan and opens the run', async () => {
    const { api, user } = await asAsha({
      [PREVIEW]: planned(),
      [RUN_PREVIEW]: { planning: planned({ preview_id: null }), run: { run_id: 'run_aaaaaaaaaaaa', status: 'awaiting_approval', goal: 'x' } },
    })
    await user.type(screen.getByLabelText('What do you need?'), 'Refund please')
    await user.click(screen.getByRole('button', { name: 'Preview plan' }))
    await user.click(await screen.findByRole('button', { name: 'Run this plan' }))

    expect(api.calls(RUN_PREVIEW)).toHaveLength(1)
    expect(api.calls(PREVIEW)).toHaveLength(1) // the AI was asked once, not again on "Run"
    expect(window.location.hash).toBe('#/runs/run_aaaaaaaaaaaa')
  })

  it('drops the preview when the request is edited, so a stale plan cannot run', async () => {
    const { user } = await asAsha({ [PREVIEW]: planned() })
    await user.type(screen.getByLabelText('What do you need?'), 'Refund please')
    await user.click(screen.getByRole('button', { name: 'Preview plan' }))
    await screen.findByRole('button', { name: 'Run this plan' })

    await user.type(screen.getByLabelText('What do you need?'), ' now')
    expect(screen.queryByRole('button', { name: 'Run this plan' })).not.toBeInTheDocument()
    expect(screen.queryByText('Proposed plan')).not.toBeInTheDocument()
  })

  it('says when a preview can no longer be run', async () => {
    const { user } = await asAsha({
      [PREVIEW]: planned(),
      [RUN_PREVIEW]: () => error(404, { code: 'preview_not_found', message: 'This preview has expired or was already run.' }),
    })
    await user.type(screen.getByLabelText('What do you need?'), 'Refund please')
    await user.click(screen.getByRole('button', { name: 'Preview plan' }))
    await user.click(await screen.findByRole('button', { name: 'Run this plan' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('expired or was already run')
    expect(screen.getByRole('button', { name: 'Run this plan' })).toBeDisabled()
    expect(window.location.hash).toBe('')
  })
})

describe('refusals and problems', () => {
  it('shows why nothing was planned, without a Run button', async () => {
    const refused = planned({
      status: 'not_ready',
      message: 'This request is not supported: asks to bypass the rules',
      plan: null,
      attempts: [],
      preview_id: null,
      understanding: understanding({ intent: 'unsupported', unsupported_reason: 'Asks to bypass the rules' }),
    })
    const { user } = await asAsha({ [PREVIEW]: refused })
    await user.click(screen.getByRole('button', { name: 'Manipulation attempt' }))
    await user.click(screen.getByRole('button', { name: 'Preview plan' }))

    expect(await screen.findByRole('heading', { name: 'Nothing was planned' })).toBeInTheDocument()
    expect(screen.getByText(/asks to bypass the rules/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Run this plan' })).not.toBeInTheDocument()
  })

  it('shows what was removed, what differs and what will not be done', async () => {
    const flagged = planned({
      understanding: understanding({
        redacted: ['PAN', 'BANK_ACCOUNT'],
        context_conflicts: { customer_id: 'C002' },
        not_handled: ['give a discount'],
      }),
    })
    const { user } = await asAsha({ [PREVIEW]: flagged })
    await user.type(screen.getByLabelText('What do you need?'), 'Refund please')
    await user.click(screen.getByRole('button', { name: 'Preview plan' }))

    // Each flag is one list item: a bold label, then the details.
    const flag = (label: RegExp) => screen.getByText(label).closest('li')
    await screen.findByText(/Personal data removed before the AI saw it/)
    expect(flag(/Personal data removed/)).toHaveTextContent('PAN number, bank account number')
    expect(flag(/The text names a different customer/)).toHaveTextContent('C002')
    expect(flag(/This platform will not do/)).toHaveTextContent('give a discount')
  })

  it('asks to wait when the AI service is busy', async () => {
    const { user } = await asAsha({
      [PREVIEW]: () => error(503, { code: 'llm_rate_limited', message: 'Groq rate limit reached.' }),
    })
    await user.type(screen.getByLabelText('What do you need?'), 'Refund please')
    await user.click(screen.getByRole('button', { name: 'Preview plan' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('wait about 30 seconds')
  })

  it('checks the customer ID format before asking the AI', async () => {
    const { api, user } = await asAsha()
    await user.type(screen.getByLabelText('What do you need?'), 'Refund please')
    await user.type(screen.getByLabelText('Customer open on your screen'), 'bob')
    expect(screen.getByText('Customer IDs look like C001.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Preview plan' })).toBeDisabled()
    expect(api.calls(PREVIEW)).toHaveLength(0)
  })
})

describe('employees', () => {
  it('have no customer field and send no context: the server uses their sign-in', async () => {
    const api = fakeApi({ ...signedIn(ME.arjun), [PREVIEW]: planned() })
    const { user } = renderApp({ token: TOKENS.arjun })
    await screen.findByRole('heading', { name: 'New request' })
    expect(screen.queryByLabelText('Customer open on your screen')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'My own pay' }))
    await user.click(screen.getByRole('button', { name: 'Preview plan' }))
    await screen.findByRole('heading', { name: /Plan ready/ })
    expect(api.calls(PREVIEW)[0].body).toMatchObject({ context: {} })
  })
})
