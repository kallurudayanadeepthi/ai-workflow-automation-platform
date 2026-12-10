// Sign-in, sign-out and what each role is offered.

import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { error, fakeApi, offlineApi } from './test/fakeApi'
import { DEMO_USERS, ME, TOKENS } from './test/fixtures'
import { renderApp, signedIn, TOKEN_KEY } from './test/render'

function tabs() {
  const nav = screen.getByRole('navigation', { name: 'Main' })
  return within(nav)
    .getAllByRole('link')
    .map((link) => link.textContent)
}

describe('demo sign-in', () => {
  it('offers every demo user, clearly marked as demo only', async () => {
    fakeApi({ 'GET /demo-users': DEMO_USERS })
    renderApp()
    expect(await screen.findByRole('heading', { name: 'Choose a demo user' })).toBeInTheDocument()
    expect(screen.getAllByRole('button')).toHaveLength(DEMO_USERS.length)
    expect(screen.getByText(/Demo only — not real authentication/)).toBeInTheDocument()
  })

  it('signs in with the chosen token and remembers it', async () => {
    const api = fakeApi(signedIn(ME.asha))
    const { user } = renderApp()
    await user.click(await screen.findByRole('button', { name: /Asha/ }))

    expect(await screen.findByRole('heading', { name: 'New request' })).toBeInTheDocument()
    expect(api.calls('GET /me')[0].token).toBe(TOKENS.asha)
    expect(localStorage.getItem(TOKEN_KEY)).toBe(TOKENS.asha)
  })

  it('forgets a token the server no longer accepts', async () => {
    fakeApi({ 'GET /demo-users': DEMO_USERS, 'GET /me': () => error(401, 'Sign in with a demo bearer token') })
    renderApp({ token: 'demo-old-token' })
    expect(await screen.findByRole('heading', { name: 'Choose a demo user' })).toBeInTheDocument()
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })

  it('signs out', async () => {
    fakeApi(signedIn(ME.asha))
    const { user } = renderApp({ token: TOKENS.asha })
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Choose a demo user' })).toBeInTheDocument()
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })

  it('switches user from the header, and the screens follow the new role', async () => {
    const api = fakeApi({ ...signedIn(ME.asha), 'GET /me': (call) => ({ status: 200, body: call.token === TOKENS.vikram ? ME.vikram : ME.asha }) })
    const { user } = renderApp({ token: TOKENS.asha })
    await screen.findByRole('heading', { name: 'New request' })
    expect(tabs()).not.toContain('Approvals')

    await user.selectOptions(screen.getByLabelText('Signed in as'), TOKENS.vikram)
    expect(await screen.findByRole('link', { name: 'Approvals' })).toBeInTheDocument()
    expect(api.calls('GET /me').at(-1)?.token).toBe(TOKENS.vikram)
  })

  it('explains how to start the backend when it is unreachable, and can retry', async () => {
    offlineApi()
    const { user } = renderApp()
    expect(await screen.findByRole('alert')).toHaveTextContent(/unreachable.*python run\.py/)

    fakeApi({ 'GET /demo-users': DEMO_USERS })
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'Choose a demo user' })).toBeInTheDocument()
  })
})

describe('what each role is offered', () => {
  it('a support agent cannot approve, so has no Approvals tab', async () => {
    fakeApi(signedIn(ME.asha))
    renderApp({ token: TOKENS.asha })
    await screen.findByRole('heading', { name: 'New request' })
    expect(tabs()).toEqual(['New request', 'Runs'])
  })

  it('a supervisor gets the Approvals tab', async () => {
    fakeApi(signedIn(ME.vikram))
    renderApp({ token: TOKENS.vikram })
    await screen.findByRole('heading', { name: 'New request' })
    expect(tabs()).toEqual(['New request', 'Runs', 'Approvals'])
  })

  it('an employee sees "My runs" and is told requests are about themselves', async () => {
    fakeApi(signedIn(ME.arjun))
    renderApp({ token: TOKENS.arjun })
    expect(await screen.findByText(/You are asking as employee/)).toHaveTextContent('E102')
    expect(tabs()).toEqual(['New request', 'My runs'])
  })

  it('an unknown page says so', async () => {
    fakeApi(signedIn(ME.asha))
    renderApp({ token: TOKENS.asha, hash: '#/admin' })
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })
})
