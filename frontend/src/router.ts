// Tiny hash-based navigation: #/new, #/runs, #/runs/<run_id>, #/approvals.
//
// The part after "#" never reaches the server, so the browser's back button
// and bookmarks work without a router library.

import { useSyncExternalStore } from 'react'

export type Route =
  | { page: 'new' }
  | { page: 'runs' }
  | { page: 'run'; runId: string }
  | { page: 'approvals' }
  | { page: 'not-found'; path: string }

export function parseRoute(hash: string): Route {
  const path = hash.replace(/^#/, '') || '/new'
  const parts = path.split('/').filter(Boolean)
  if (parts.length === 1 && parts[0] === 'new') return { page: 'new' }
  if (parts.length === 1 && parts[0] === 'runs') return { page: 'runs' }
  if (parts.length === 2 && parts[0] === 'runs') return { page: 'run', runId: decodeURIComponent(parts[1]) }
  if (parts.length === 1 && parts[0] === 'approvals') return { page: 'approvals' }
  return { page: 'not-found', path }
}

export const href = {
  newRequest: '#/new',
  runs: '#/runs',
  run: (runId: string) => `#/runs/${encodeURIComponent(runId)}`,
  approvals: '#/approvals',
}

export function navigate(to: string): void {
  window.location.hash = to
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener('hashchange', onChange)
  return () => window.removeEventListener('hashchange', onChange)
}

export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash)
  return parseRoute(hash)
}
