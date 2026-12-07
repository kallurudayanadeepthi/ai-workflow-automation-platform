import { useEffect, useState } from 'react'
import './App.css'

type HealthResponse = {
  status: string
  service: string
  phase: string
}

const HEALTH_URL = 'http://127.0.0.1:8000/health'

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false

    fetch(HEALTH_URL)
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`Request failed with status ${response.status}`)
        }
        return (await response.json()) as HealthResponse
      })
      .then((data) => {
        if (!cancelled) {
          setHealth(data)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setError(
            'The API is unreachable. Start the backend on port 8000, then refresh this page.',
          )
        }
      })

    return () => {
      cancelled = true
    }
  }, [])

  return (
    <main>
      <p className="eyebrow">Phase 1</p>
      <h1>AI Workflow Platform</h1>
      <p className="lede">
        This page only checks that the React app can reach the FastAPI process.
      </p>

      <section aria-live="polite">
        <h2>Backend health</h2>
        {health ? (
          <dl>
            <div>
              <dt>Status</dt>
              <dd>{health.status}</dd>
            </div>
            <div>
              <dt>Service</dt>
              <dd>{health.service}</dd>
            </div>
            <div>
              <dt>Phase</dt>
              <dd>{health.phase}</dd>
            </div>
          </dl>
        ) : error ? (
          <p className="error" role="alert">
            {error}
          </p>
        ) : (
          <p>Checking {HEALTH_URL}…</p>
        )}
      </section>
    </main>
  )
}
