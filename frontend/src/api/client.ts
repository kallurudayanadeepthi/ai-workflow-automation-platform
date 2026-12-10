// The one place that talks to the backend.
//
// Every call adds the demo token, sends and parses JSON, and turns a failed
// response into an ApiError with a message a person can read. Screens never
// call fetch() themselves.

export const API_BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'

export class ApiError extends Error {
  readonly status: number // 0 when the API could not be reached at all
  readonly detail: unknown // FastAPI's "detail", for screens that show more (e.g. a refused plan)

  constructor(status: number, message: string, detail: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

type RequestOptions = {
  token?: string | null
  method?: 'GET' | 'POST'
  body?: unknown
  signal?: AbortSignal
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { token, method = 'GET', body, signal } = options
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(
      0,
      `The API at ${API_BASE_URL} is unreachable. Start the backend (python run.py), then try again.`,
      null,
    )
  }

  const text = await response.text()
  const data: unknown = text ? parseJson(text) : null
  if (!response.ok) {
    const detail = isRecord(data) && 'detail' in data ? data.detail : data
    throw new ApiError(response.status, describeError(response.status, detail), detail)
  }
  return data as T
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function parseJson(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

// FastAPI errors come in three shapes: a string, our own {message, ...}
// object, or a list of field errors from request validation.
function describeError(status: number, detail: unknown): string {
  if (typeof detail === 'string' && detail) return detail
  if (isRecord(detail) && typeof detail.message === 'string') return detail.message
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item) => {
        if (!isRecord(item)) return String(item)
        const where = Array.isArray(item.loc) ? item.loc.slice(1).join('.') : ''
        return where ? `${where}: ${String(item.msg)}` : String(item.msg)
      })
      .join('; ')
  }
  const fallback: Record<number, string> = {
    401: 'Please sign in again.',
    403: 'Your role is not allowed to do this.',
    404: 'Not found, or not visible to you.',
    409: 'This was already done, or is no longer possible.',
    429: 'Too many requests. Wait a moment and try again.',
  }
  return fallback[status] ?? `The server answered with an error (HTTP ${status}).`
}
