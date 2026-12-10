import { Header } from './components/Header'
import { DemoNotice, SignIn } from './components/SignIn'
import { ErrorMessage, Loading } from './components/Status'
import { NewRequestPage } from './pages/NewRequestPage'
import { ApprovalsPage } from './pages/ApprovalsPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { RunPage } from './pages/RunPage'
import { RunsPage } from './pages/RunsPage'
import { useRoute, type Route } from './router'
import { useSession } from './session/session'
import './App.css'

export default function App() {
  const { status, error, retry, token } = useSession()
  const route = useRoute()

  if (status === 'connecting') {
    return (
      <main className="page narrow">
        <Loading label="Connecting to the API…" />
      </main>
    )
  }
  if (status === 'offline') {
    return (
      <main className="page narrow">
        <h1>AI Workflow Platform</h1>
        <ErrorMessage message={error ?? 'The API is unreachable.'} onRetry={retry} />
      </main>
    )
  }
  if (status === 'signed-out') return <SignIn />

  return (
    <>
      <Header route={route} />
      <main className="content">
        {/* key: switching demo user starts every screen afresh */}
        <CurrentPage key={token} route={route} />
      </main>
      <footer className="app-footer">
        <DemoNotice />
      </footer>
    </>
  )
}

function CurrentPage({ route }: { route: Route }) {
  switch (route.page) {
    case 'new':
      return <NewRequestPage />
    case 'runs':
      return <RunsPage />
    case 'run':
      return <RunPage runId={route.runId} />
    case 'approvals':
      return <ApprovalsPage />
    case 'not-found':
      return <NotFoundPage path={route.path} />
  }
}
