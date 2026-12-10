import { describe, expect, it } from 'vitest'

import { href, parseRoute } from './router'

describe('parseRoute', () => {
  it.each([
    ['', { page: 'new' }],
    ['#/new', { page: 'new' }],
    ['#/runs', { page: 'runs' }],
    ['#/runs/run_0123456789ab', { page: 'run', runId: 'run_0123456789ab' }],
    ['#/approvals', { page: 'approvals' }],
    ['#/admin', { page: 'not-found', path: '/admin' }],
    ['#/runs/a/b', { page: 'not-found', path: '/runs/a/b' }],
  ])('%s', (hash, route) => {
    expect(parseRoute(hash)).toEqual(route)
  })

  it('round-trips a run link, even with odd characters', () => {
    expect(parseRoute(href.run('run x/1'))).toEqual({ page: 'run', runId: 'run x/1' })
  })
})
