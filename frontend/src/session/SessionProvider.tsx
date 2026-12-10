import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { api, ApiError } from '../api/client'
import type { DemoUser, Me } from '../api/types'
import { SessionContext, type Session, type SessionStatus } from './session'

// DEMO ONLY: the token is a public demo token, kept so a page refresh keeps
// you signed in. A real app would use the identity provider's sign-in instead.
const STORAGE_KEY = 'ai-workflow.demo-token'

function storedToken(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
}

function storeToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(STORAGE_KEY, token)
    else localStorage.removeItem(STORAGE_KEY)
  } catch {
    // Storage can be blocked (private mode); sign-in then lasts until refresh.
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(storedToken)
  const [me, setMe] = useState<Me | null>(null)
  const [demoUsers, setDemoUsers] = useState<DemoUser[]>([])
  const [status, setStatus] = useState<SessionStatus>('connecting')
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0) // bump to retry after the API was offline

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller

    async function load() {
      setStatus('connecting')
      setError(null)
      try {
        setDemoUsers(await api<DemoUser[]>('/demo-users', { signal }))
        if (!token) {
          setMe(null)
          setStatus('signed-out')
          return
        }
        setMe(await api<Me>('/me', { token, signal }))
        setStatus('signed-in')
      } catch (err) {
        if (signal.aborted) return
        if (err instanceof ApiError && err.status === 401) {
          // The stored token is no longer a demo token: sign out.
          storeToken(null)
          setToken(null)
          setMe(null)
          setStatus('signed-out')
          return
        }
        setError(err instanceof Error ? err.message : String(err))
        setStatus('offline')
      }
    }

    void load()
    return () => controller.abort()
  }, [token, attempt])

  // Change token, user and status together: no screen may ever see a new token
  // with the previous user's details (or no user at all while "signed in").
  const signIn = useCallback((next: string) => {
    storeToken(next)
    setToken(next)
    setMe(null)
    setStatus('connecting')
  }, [])

  const signOut = useCallback(() => {
    storeToken(null)
    setToken(null)
    setMe(null)
    setStatus('signed-out')
  }, [])

  const retry = useCallback(() => setAttempt((n) => n + 1), [])

  const session = useMemo<Session>(
    () => ({ status, error, token, me, demoUsers, signIn, signOut, retry }),
    [status, error, token, me, demoUsers, signIn, signOut, retry],
  )

  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>
}
