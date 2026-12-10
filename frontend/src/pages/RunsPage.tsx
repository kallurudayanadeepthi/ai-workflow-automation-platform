// Run history: newest first, filtered by status. The server decides which runs
// you may see (your domain; for employees, only the runs they started).

import { useEffect, useState } from 'react'

import { api } from '../api/client'
import type { RunStatus, RunSummary } from '../api/types'
import { StatusBadge } from '../components/StatusBadge'
import { ErrorMessage, Loading } from '../components/Status'
import { formatDateTime, RUN_STATUS } from '../format'
import { href } from '../router'
import { useSignedIn } from '../session/session'

const PAGE_SIZE = 20
const FILTERS: (RunStatus | 'all')[] = ['all', 'awaiting_approval', 'running', 'completed', 'failed', 'rejected']

function fetchRuns(token: string, filter: RunStatus | 'all', offset: number, signal?: AbortSignal) {
  const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
  if (filter !== 'all') params.set('status', filter)
  return api<RunSummary[]>(`/runs?${params}`, { token, signal })
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export function RunsPage() {
  const { token, me } = useSignedIn()
  const [filter, setFilter] = useState<RunStatus | 'all'>('all')
  const [runs, setRuns] = useState<RunSummary[] | null>(null) // null: loading the first page
  const [hasMore, setHasMore] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [refreshes, setRefreshes] = useState(0) // bump to load the first page again

  useEffect(() => {
    const controller = new AbortController()
    fetchRuns(token, filter, 0, controller.signal)
      .then((page) => {
        setRuns(page)
        setHasMore(page.length === PAGE_SIZE)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(message(err))
      })
    return () => controller.abort()
  }, [token, filter, refreshes])

  function changeFilter(value: RunStatus | 'all') {
    setFilter(value)
    setRuns(null)
    setError(null)
  }

  function refresh() {
    setError(null)
    setRefreshes((n) => n + 1)
  }

  async function loadMore() {
    if (!runs) return
    setLoadingMore(true)
    try {
      const page = await fetchRuns(token, filter, runs.length)
      setRuns([...runs, ...page])
      setHasMore(page.length === PAGE_SIZE)
    } catch (err) {
      setError(message(err))
    } finally {
      setLoadingMore(false)
    }
  }

  return (
    <section>
      <h1>{me.own_runs_only ? 'My runs' : 'Runs'}</h1>
      <p className="lede">
        {me.own_runs_only
          ? 'The requests you started, newest first.'
          : 'Every run in your area, newest first. Open one to see each step and its audit trail.'}
      </p>

      <div className="toolbar">
        <label htmlFor="status-filter" className="small">
          Status
        </label>
        <select id="status-filter" value={filter} onChange={(event) => changeFilter(event.target.value as RunStatus | 'all')}>
          {FILTERS.map((value) => (
            <option key={value} value={value}>
              {value === 'all' ? 'All' : RUN_STATUS[value].label}
            </option>
          ))}
        </select>
        <button type="button" className="secondary" onClick={refresh}>
          Refresh
        </button>
      </div>

      {error && <ErrorMessage message={error} onRetry={refresh} />}
      {runs === null && !error && <Loading />}
      {runs !== null && runs.length === 0 && (
        <p className="placeholder">
          No runs{filter !== 'all' ? ` with status “${RUN_STATUS[filter].label}”` : ''} yet.{' '}
          <a href={href.newRequest}>Start a new request</a>.
        </p>
      )}
      {runs !== null && runs.length > 0 && (
        <div className="table-wrap">
          <table className="runs-table">
            <thead>
              <tr>
                <th scope="col">Status</th>
                <th scope="col">Request</th>
                {!me.own_runs_only && <th scope="col">Started by</th>}
                <th scope="col">Steps</th>
                <th scope="col">Started</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.run_id}>
                  <td>
                    <StatusBadge {...RUN_STATUS[run.status]} />
                  </td>
                  <td>
                    <a href={href.run(run.run_id)} className="run-link">
                      {run.goal}
                    </a>
                    {run.request_text && <span className="run-request">“{run.request_text}”</span>}
                  </td>
                  {!me.own_runs_only && <td>{run.requested_by ?? '—'}</td>}
                  <td className="nowrap">{stepProgress(run)}</td>
                  <td className="nowrap">{formatDateTime(run.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {hasMore && runs && (
        <button type="button" className="secondary load-more" onClick={() => void loadMore()} disabled={loadingMore}>
          {loadingMore ? 'Loading…' : 'Load more'}
        </button>
      )}
    </section>
  )
}

function stepProgress(run: RunSummary): string {
  const counts = run.step_counts
  const total = Object.values(counts).reduce((sum, n) => sum + (n ?? 0), 0)
  return `${counts.succeeded ?? 0} of ${total} done`
}
