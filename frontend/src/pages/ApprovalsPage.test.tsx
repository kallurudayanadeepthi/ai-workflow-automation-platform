import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { error, fakeApi, type Route } from '../test/fakeApi'
import { approval, ME, run, TOKENS } from '../test/fixtures'
import { renderApp, signedIn } from '../test/render'

const DECIDE = 'POST /approvals/apr_0123456789ab_s5/decision'

async function openInbox(me = ME.vikram, token = TOKENS.vikram, routes: Record<string, Route> = {}) {
  const api = fakeApi({ ...signedIn(me), 'GET /approvals': [approval()], ...routes })
  const view = renderApp({ token, hash: '#/approvals' })
  const card = (await screen.findByRole('heading', { name: /issue_refund · step s5/ })).closest('article')!
  return { api, card: within(card), ...view }
}

describe('approvals inbox', () => {
  it('shows the waiting step with the money involved', async () => {
    const { api, card } = await openInbox()
    expect(api.calls('GET /approvals')[0].query.get('status')).toBe('pending')
    expect(card.getByText('72000.00')).toBeInTheDocument()
    expect(card.getByText('High risk')).toBeInTheDocument()
    expect(card.getByText('Waiting for you')).toBeInTheDocument()
  })

  it('needs a reason before Reject is possible', async () => {
    const { card, user } = await openInbox()
    expect(card.getByRole('button', { name: 'Reject' })).toBeDisabled()
    await user.type(card.getByLabelText(/Comment/), 'Damage not visible')
    expect(card.getByRole('button', { name: 'Reject' })).toBeEnabled()
  })

  it('approves, and shows that the run continued', async () => {
    const outcome = {
      approval: approval({ status: 'approved', decided_by: 'supervisor.vikram' }),
      run: run({ status: 'completed' }),
    }
    const { api, card, user } = await openInbox(ME.vikram, TOKENS.vikram, { [DECIDE]: outcome })
    await user.type(card.getByLabelText(/Comment/), 'Photos confirm the damage')
    await user.click(card.getByRole('button', { name: 'Approve' }))

    expect(await card.findByText(/The run is now/)).toHaveTextContent('Approved. The run is now completed.')
    expect(api.calls(DECIDE)[0].body).toEqual({ decision: 'approve', comment: 'Photos confirm the damage' })
    expect(card.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })

  it('shows the server’s reason when a decision is refused', async () => {
    const { card, user } = await openInbox(ME.vikram, TOKENS.vikram, {
      [DECIDE]: () => error(409, { code: 'already_decided', message: 'Approval was already approved by supervisor.neha' }),
    })
    await user.click(card.getByRole('button', { name: 'Approve' }))
    expect(await card.findByRole('alert')).toHaveTextContent('already approved by supervisor.neha')
  })

  it('does not offer a decision on your own run (four-eyes)', async () => {
    const own = approval({ requested_by: 'supervisor.vikram' })
    const { card } = await openInbox(ME.vikram, TOKENS.vikram, { 'GET /approvals': [own] })
    expect(card.getByText(/another reviewer must decide/)).toBeInTheDocument()
    expect(card.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })

  it('tells roles without approval rights where to go', async () => {
    fakeApi(signedIn(ME.asha))
    renderApp({ token: TOKENS.asha, hash: '#/approvals' })
    expect(await screen.findByText(/Your role cannot approve steps/)).toBeInTheDocument()
  })
})
