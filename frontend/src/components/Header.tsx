import { ROLE_LABELS } from '../api/types'
import { href, type Route } from '../router'
import { useSession, useSignedIn } from '../session/session'

type Tab = { label: string; to: string; active: boolean }

export function Header({ route }: { route: Route }) {
  const { demoUsers, signIn, signOut, token } = useSession()
  const { me } = useSignedIn()

  const tabs: Tab[] = [
    { label: 'New request', to: href.newRequest, active: route.page === 'new' },
    { label: me.own_runs_only ? 'My runs' : 'Runs', to: href.runs, active: route.page === 'runs' || route.page === 'run' },
  ]
  if (me.can_approve.length > 0) {
    tabs.push({ label: 'Approvals', to: href.approvals, active: route.page === 'approvals' })
  }

  return (
    <header className="app-header">
      <div className="app-header-inner">
        <a className="brand" href={href.newRequest}>
          AI Workflow Platform
        </a>

        <nav aria-label="Main">
          <ul className="tabs">
            {tabs.map((tab) => (
              <li key={tab.to}>
                <a href={tab.to} className={tab.active ? 'tab active' : 'tab'} aria-current={tab.active ? 'page' : undefined}>
                  {tab.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>

        <div className="user-switcher">
          <span className="badge demo" title="Demo sign-in: not real authentication">
            Demo
          </span>
          <label className="visually-hidden" htmlFor="demo-user">
            Signed in as
          </label>
          <select id="demo-user" value={token ?? ''} onChange={(event) => signIn(event.target.value)}>
            {demoUsers.map((user) => (
              <option key={user.token} value={user.token}>
                {user.display_name}
              </option>
            ))}
          </select>
          <button type="button" className="link-button" onClick={signOut}>
            Sign out
          </button>
        </div>
      </div>
      <p className="role-line">
        <span className="badge neutral">{ROLE_LABELS[me.role]}</span> {me.role_description}
      </p>
    </header>
  )
}
