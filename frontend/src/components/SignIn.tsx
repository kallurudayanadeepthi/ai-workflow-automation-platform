import { ROLE_LABELS, type DemoUser, type Role } from '../api/types'
import { useSession } from '../session/session'

// What each demo user is for, so a visitor knows whom to pick.
const ROLE_HINTS: Record<Role, string> = {
  support_agent: 'Sends customer requests (refunds, replacements). Cannot approve.',
  support_supervisor: 'Can also approve refunds and replacements started by agents.',
  hr_analyst: 'Checks any employee’s payroll. Read-only.',
  employee: 'Checks their own pay, and nobody else’s.',
}

export function SignIn() {
  const { demoUsers, signIn } = useSession()

  return (
    <main className="page narrow">
      <p className="eyebrow">Enterprise AI workflow automation</p>
      <h1>Choose a demo user</h1>
      <p className="lede">
        Each user has one role. What you may ask, see and approve depends on it, and the server checks this on every
        request.
      </p>
      <DemoNotice />
      <ul className="user-grid">
        {demoUsers.map((user: DemoUser) => (
          <li key={user.token}>
            <button type="button" className="user-card" onClick={() => signIn(user.token)}>
              <span className="user-card-name">{user.display_name}</span>
              <span className="badge neutral">{ROLE_LABELS[user.role]}</span>
              <span className="user-card-hint">{ROLE_HINTS[user.role]}</span>
            </button>
          </li>
        ))}
      </ul>
    </main>
  )
}

export function DemoNotice() {
  return (
    <p className="notice" role="note">
      <strong>Demo only — not real authentication.</strong> These are public demo users with synthetic data. A real
      deployment would sign in through the company’s identity provider.
    </p>
  )
}
