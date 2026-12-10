import { act, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { error, fakeApi } from '../test/fakeApi'
import { approval, ME, run, step, TOKENS } from '../test/fixtures'
import { renderApp, signedIn } from '../test/render'

const RUN = 'GET /runs/run_0123456789ab'
const HASH = '#/runs/run_0123456789ab'

const waiting = run({
  status: 'awaiting_approval',
  domain: 'customer_support',
  role: 'support_agent',
  requested_by: 'agent.asha',
  goal: 'Refund customer C001',
  stages: [['s1'], ['s5']],
  steps: [
    step({ step_id: 's1', tool: 'calculate_refund_amount', output: { refund_amount: '72000.00' } }),
    step({ step_id: 's5', tool: 'issue_refund', status: 'awaiting_approval', approval_request: approval().request }),
  ],
})

afterEach(() => {
  vi.useRealTimers()
})

describe('a run', () => {
  it('leads with the answer of a completed run, then the steps, timeline and planning', async () => {
    fakeApi({ ...signedIn(ME.arjun), [RUN]: run() })
    renderApp({ token: TOKENS.arjun, hash: HASH })

    expect(await screen.findByRole('heading', { name: 'Result' })).toBeInTheDocument()
    expect(screen.getByText('E102 was underpaid by INR 14,100.00 in 2025-12.')).toBeInTheDocument()
    expect(screen.getByText('compare_salary_with_payroll')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Audit timeline' })).toBeInTheDocument()
    expect(screen.getByText('Yes: the previewed plan ran unchanged')).toBeInTheDocument()
  })

  it('shows what a waiting run needs, and sends a reviewer to Approvals', async () => {
    fakeApi({ ...signedIn(ME.vikram), [RUN]: waiting })
    renderApp({ token: TOKENS.vikram, hash: HASH })

    expect(await screen.findByRole('heading', { name: /Waiting for a human decision on step s5/ })).toBeInTheDocument()
    expect(screen.getByText('72000.00')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Review it in Approvals/ })).toHaveAttribute('href', '#/approvals')
  })

  it('tells the requester that someone else must approve', async () => {
    fakeApi({ ...signedIn(ME.asha), [RUN]: waiting })
    renderApp({ token: TOKENS.asha, hash: HASH })
    expect(await screen.findByText(/A reviewer with approval rights must decide/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Review it in Approvals/ })).not.toBeInTheDocument()
  })

  it('explains a failure', async () => {
    const failed = run({
      status: 'failed',
      steps: [step({ step_id: 's1', tool: 'get_employee', status: 'failed', error: "Employee 'E105' not found (HTTP 404)" })],
      stages: [['s1']],
    })
    fakeApi({ ...signedIn(ME.meera), [RUN]: failed })
    renderApp({ token: TOKENS.meera, hash: HASH })
    expect(await screen.findByRole('heading', { name: 'The run stopped because a step failed' })).toBeInTheDocument()
    expect(screen.getAllByText(/Employee 'E105' not found/).length).toBeGreaterThan(0)
  })

  it('says "not found" for a run you may not see', async () => {
    fakeApi({ ...signedIn(ME.arjun), [RUN]: () => error(404, "Run 'run_0123456789ab' not found") })
    renderApp({ token: TOKENS.arjun, hash: HASH })
    expect(await screen.findByRole('heading', { name: 'Run not found' })).toBeInTheDocument()
  })

  it('refreshes itself while waiting, and stops once the run is finished', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const api = fakeApi({ ...signedIn(ME.vikram), [RUN]: waiting })
    renderApp({ token: TOKENS.vikram, hash: HASH })
    await screen.findByRole('heading', { name: /Waiting for a human decision/ })
    expect(api.calls(RUN)).toHaveLength(1)

    api.routes[RUN] = run({ ...waiting, status: 'completed', steps: [step({ step_id: 's1', tool: 'send', output: { message: 'Refund sent.' } })] })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4100)
    })
    expect(await screen.findByText('Refund sent.')).toBeInTheDocument()
    expect(api.calls(RUN)).toHaveLength(2)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000)
    })
    expect(api.calls(RUN)).toHaveLength(2) // finished: no more polling
  })
})
