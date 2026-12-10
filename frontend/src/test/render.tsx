// Render the whole dashboard, signed in as a demo user (or signed out).

import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import App from '../App'
import type { Me } from '../api/types'
import { SessionProvider } from '../session/SessionProvider'
import { DEMO_USERS } from './fixtures'

export const TOKEN_KEY = 'ai-workflow.demo-token' // as in SessionProvider

export function renderApp({ token, hash }: { token?: string; hash?: string } = {}) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  if (hash) window.location.hash = hash
  const user = userEvent.setup()
  render(
    <SessionProvider>
      <App />
    </SessionProvider>,
  )
  return { user }
}

// The answers every signed-in screen needs.
export function signedIn(me: Me) {
  return { 'GET /demo-users': DEMO_USERS, 'GET /me': me }
}
