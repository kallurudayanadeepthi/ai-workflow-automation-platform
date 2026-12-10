import { describe, expect, it, vi } from 'vitest'

import { error, fakeApi, offlineApi } from '../test/fakeApi'
import { api, ApiError } from './client'

describe('api()', () => {
  it('sends the demo token and JSON, and returns the parsed answer', async () => {
    const fake = fakeApi({ 'POST /requests/plan': { status: 'planned' } })
    const answer = await api('/requests/plan', { token: 'demo-agent-asha', method: 'POST', body: { text: 'hi' } })
    expect(answer).toEqual({ status: 'planned' })
    const [call] = fake.calls('POST /requests/plan')
    expect(call.token).toBe('demo-agent-asha')
    expect(call.body).toEqual({ text: 'hi' })
  })

  it.each([
    ['a plain message', 'Run not found', 'Run not found'],
    ['our {code, message} errors', { code: 'own_request', message: 'Someone else must approve it' }, 'Someone else must approve it'],
    [
      'FastAPI field errors',
      [{ loc: ['body', 'context', 'customer_id'], msg: 'String should match pattern' }],
      'context.customer_id: String should match pattern',
    ],
  ])('turns %s into a readable message', async (_, detail, message) => {
    fakeApi({ 'GET /x': () => error(422, detail) })
    const failure = await api('/x').catch((err: unknown) => err)
    expect(failure).toBeInstanceOf(ApiError)
    expect((failure as ApiError).message).toBe(message)
    expect((failure as ApiError).detail).toEqual(detail)
  })

  it('explains a status without details', async () => {
    fakeApi({ 'GET /x': () => ({ status: 403 }) })
    await expect(api('/x')).rejects.toThrow('Your role is not allowed to do this.')
  })

  it('says how to fix an unreachable API', async () => {
    offlineApi()
    const failure = (await api('/me').catch((err: unknown) => err)) as ApiError
    expect(failure.status).toBe(0)
    expect(failure.message).toMatch(/unreachable.*python run\.py/)
  })

  it('lets a cancelled request stay cancelled', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new DOMException('aborted', 'AbortError'))))
    await expect(api('/me')).rejects.toMatchObject({ name: 'AbortError' })
  })
})
