// Who is signed in (demo sign-in), shared with every screen through React context.

import { createContext, useContext } from 'react'

import type { DemoUser, Me } from '../api/types'

export type SessionStatus = 'connecting' | 'offline' | 'signed-out' | 'signed-in'

export type Session = {
  status: SessionStatus
  error: string | null
  token: string | null
  me: Me | null // set when status is 'signed-in'
  demoUsers: DemoUser[]
  signIn: (token: string) => void
  signOut: () => void
  retry: () => void
}

export const SessionContext = createContext<Session | null>(null)

export function useSession(): Session {
  const session = useContext(SessionContext)
  if (!session) throw new Error('useSession must be used inside <SessionProvider>')
  return session
}

// For screens that only render once someone is signed in.
export function useSignedIn(): { token: string; me: Me } {
  const { token, me } = useSession()
  if (!token || !me) throw new Error('useSignedIn needs a signed-in user')
  return { token, me }
}
