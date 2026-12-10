import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { fakeApi } from '../test/fakeApi'
import { ME, summary, TOKENS } from '../test/fixtures'
import { renderApp, signedIn } from '../test/render'

describe('run history', () => {
  it('lists runs with the request, who started them and progress', async () => {
    fakeApi({
      ...signedIn(ME.meera),
      'GET /runs': [summary({ step_counts: { succeeded: 3, pending: 1, skipped: 1 } })],
    })
    renderApp({ token: TOKENS.meera, hash: '#/runs' })

    const row = (await screen.findByRole('link', { name: 'Check E102 payroll for 2025-12' })).closest('tr')!
    expect(within(row).getByText('Completed')).toBeInTheDocument()
    expect(within(row).getByText('“My December 2025 salary looks low.”')).toBeInTheDocument()
    expect(within(row).getByText('employee.arjun')).toBeInTheDocument()
    expect(within(row).getByText('3 of 5 done')).toBeInTheDocument()
  })

  it('asks the server for one status only when filtered', async () => {
    const api = fakeApi({ ...signedIn(ME.meera), 'GET /runs': [] })
    const { user } = renderApp({ token: TOKENS.meera, hash: '#/runs' })
    await screen.findByText(/No runs/)
    expect(api.calls('GET /runs')[0].query.get('status')).toBeNull()

    await user.selectOptions(screen.getByLabelText('Status'), 'failed')
    expect(await screen.findByText(/No runs with status “Failed” yet/)).toBeInTheDocument()
    expect(api.calls('GET /runs').at(-1)?.query.get('status')).toBe('failed')
  })

  it('employees see "My runs" without a "Started by" column', async () => {
    fakeApi({ ...signedIn(ME.arjun), 'GET /runs': [summary()] })
    renderApp({ token: TOKENS.arjun, hash: '#/runs' })
    expect(await screen.findByRole('heading', { name: 'My runs' })).toBeInTheDocument()
    await screen.findByRole('table')
    expect(screen.queryByRole('columnheader', { name: 'Started by' })).not.toBeInTheDocument()
  })

  it('offers more when a full page came back', async () => {
    const page = Array.from({ length: 20 }, (_, i) => summary({ run_id: `run_${String(i).padStart(12, '0')}` }))
    const api = fakeApi({
      ...signedIn(ME.meera),
      'GET /runs': (call) => ({ status: 200, body: call.query.get('offset') === '0' ? page : [summary({ run_id: 'run_last00000000' })] }),
    })
    const { user } = renderApp({ token: TOKENS.meera, hash: '#/runs' })
    await user.click(await screen.findByRole('button', { name: 'Load more' }))
    expect(await screen.findAllByRole('row')).toHaveLength(22) // header + 21 runs
    expect(api.calls('GET /runs').at(-1)?.query.get('offset')).toBe('20')
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
  })
})
