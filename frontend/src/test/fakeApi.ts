// A stand-in for the backend: each test lists what the API answers, and can
// check afterwards exactly what the dashboard sent. No server, no AI.
//
//   const api = fakeApi({
//     'GET /me': ME.agent,
//     'POST /requests/plan': (call) => ({ status: 200, body: PLANNED }),
//   })
//   ... render, click ...
//   expect(api.calls('POST /requests/plan')[0].body).toEqual({ ... })

import { vi } from 'vitest'

import { API_BASE_URL } from '../api/client'

export type Call = {
  method: string
  path: string // without the query string
  query: URLSearchParams
  token: string | null
  body: unknown
}

export type Reply = { status: number; body?: unknown }
// A fixed JSON answer (status 200), or a function that decides per call.
export type Route = ((call: Call) => Reply) | object | string | number | boolean | null

export function fakeApi(routes: Record<string, Route>) {
  const log: Call[] = []

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input))
    const method = (init.method ?? 'GET').toUpperCase()
    const headers = (init.headers ?? {}) as Record<string, string>
    const call: Call = {
      method,
      path: url.pathname,
      query: url.searchParams,
      token: headers.Authorization?.replace(/^Bearer /, '') ?? null,
      body: typeof init.body === 'string' ? JSON.parse(init.body) : undefined,
    }
    log.push(call)

    if (!String(input).startsWith(API_BASE_URL)) throw new Error(`Unexpected URL ${String(input)}`)
    const route = routes[`${method} ${url.pathname}`]
    if (route === undefined) return json(404, { detail: `No fake route for ${method} ${url.pathname}` })
    const reply: Reply = typeof route === 'function' ? (route as (c: Call) => Reply)(call) : { status: 200, body: route }
    return json(reply.status, reply.body)
  })

  vi.stubGlobal('fetch', fetchMock)
  return {
    fetch: fetchMock,
    calls: (key: string) => log.filter((c) => `${c.method} ${c.path}` === key),
    routes, // tests may change an answer midway, e.g. after a decision
  }
}

// The API cannot be reached at all (backend not started).
export function offlineApi() {
  vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))))
}

function json(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

export function error(status: number, detail: unknown): Reply {
  return { status, body: { detail } }
}
