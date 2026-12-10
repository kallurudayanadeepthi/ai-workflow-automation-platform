// New request: describe it, see what the AI understood and planned, then run exactly that plan.
//
//   1. "Preview plan"   POST /requests/plan              the AI understands and plans; nothing runs
//   2. "Run this plan"  POST /requests/previews/{id}/run runs the plan shown, unchanged (no second AI call)

import { useState, type FormEvent } from 'react'

import { api, ApiError } from '../api/client'
import type { PlanningResponse, PlanningStatus, RequestContext, RequestRunResponse } from '../api/types'
import { PlanView } from '../components/PlanView'
import { ErrorMessage } from '../components/Status'
import { Understanding } from '../components/Understanding'
import { EXAMPLES, type Example } from '../examples'
import { formatMs, formatNumber, planningCost } from '../format'
import { href, navigate } from '../router'
import { useSignedIn } from '../session/session'

const MAX_CHARS = 2000
const CUSTOMER_ID = /^C\d{1,10}$/

type Busy = 'planning' | 'running' | null

export function NewRequestPage() {
  const { token, me } = useSignedIn()
  const supportRole = me.domains.includes('customer_support')

  const [text, setText] = useState('')
  const [customerId, setCustomerId] = useState('')
  const [preview, setPreview] = useState<PlanningResponse | null>(null)
  const [busy, setBusy] = useState<Busy>(null)
  const [error, setError] = useState<string | null>(null)

  const customerInvalid = customerId !== '' && !CUSTOMER_ID.test(customerId)
  const canPreview = text.trim() !== '' && text.length <= MAX_CHARS && !customerInvalid && busy === null

  // Editing the request makes an earlier preview stale: it must not be run.
  function edit(update: () => void) {
    update()
    setPreview(null)
    setError(null)
  }

  function applyExample(example: Example) {
    edit(() => {
      setText(example.text)
      setCustomerId(example.customerId ?? '')
    })
  }

  async function onPreview(event: FormEvent) {
    event.preventDefault()
    if (!canPreview) return
    const context: RequestContext = supportRole && customerId ? { customer_id: customerId } : {}
    setBusy('planning')
    setError(null)
    setPreview(null)
    try {
      setPreview(await api<PlanningResponse>('/requests/plan', { token, method: 'POST', body: { text, context } }))
    } catch (err) {
      setError(describe(err))
    } finally {
      setBusy(null)
    }
  }

  async function onRun() {
    if (!preview?.preview_id) return
    setBusy('running')
    setError(null)
    try {
      const result = await api<RequestRunResponse>(`/requests/previews/${preview.preview_id}/run`, {
        token,
        method: 'POST',
      })
      navigate(href.run(result.run.run_id))
    } catch (err) {
      setError(describe(err))
      if (err instanceof ApiError && err.status === 404) setPreview({ ...preview, preview_id: null })
      setBusy(null)
    }
  }

  return (
    <div className="new-request">
      <section className="page-intro">
        <h1>New request</h1>
        <p className="lede">
          Describe what you need in plain language. The AI proposes a plan; nothing happens until you run it, and
          high-risk steps still wait for a person to approve.
        </p>
      </section>

      <form className="card request-form" onSubmit={onPreview}>
        <div className="examples">
          <span className="muted small">Examples:</span>
          {EXAMPLES[me.role].map((example) => (
            <button key={example.label} type="button" className="chip" onClick={() => applyExample(example)}>
              {example.label}
            </button>
          ))}
        </div>

        <label htmlFor="request-text" className="field-label">
          What do you need?
        </label>
        <textarea
          id="request-text"
          rows={4}
          maxLength={MAX_CHARS}
          value={text}
          onChange={(event) => edit(() => setText(event.target.value))}
          placeholder={
            supportRole
              ? 'e.g. My laptop arrived damaged. I purchased it 10 days ago and want a refund.'
              : 'e.g. My December 2025 salary looks lower than expected.'
          }
        />
        <p className="muted small field-hint">
          {text.length} / {MAX_CHARS} characters. Personal numbers (PAN, bank account, card, phone, email) are removed
          before the text is sent to the AI.
        </p>

        {supportRole && (
          <div className="field-row">
            <label htmlFor="customer-id" className="field-label">
              Customer open on your screen
            </label>
            <input
              id="customer-id"
              value={customerId}
              onChange={(event) => edit(() => setCustomerId(event.target.value.trim().toUpperCase()))}
              placeholder="e.g. C001"
              aria-invalid={customerInvalid}
              aria-describedby="customer-hint"
              size={12}
            />
            <span id="customer-hint" className={customerInvalid ? 'field-error small' : 'muted small'}>
              {customerInvalid ? 'Customer IDs look like C001.' : 'Optional. It wins over any ID written in the text.'}
            </span>
          </div>
        )}
        {me.employee_id && (
          <p className="muted small">
            You are asking as employee <strong>{me.employee_id}</strong>, about your own records only.
          </p>
        )}

        <div className="actions">
          <button type="submit" disabled={!canPreview}>
            {busy === 'planning' ? 'Asking the AI…' : 'Preview plan'}
          </button>
          <span className="muted small">
            Each preview asks the AI model once (about 4,000 tokens; the free tier allows about two a minute).
          </span>
        </div>
      </form>

      <div aria-live="polite">
        {error && <ErrorMessage message={error} />}
        {preview && <PreviewResult preview={preview} busy={busy} onRun={onRun} />}
      </div>
    </div>
  )
}

const STATUS_TONE: Record<PlanningStatus, string> = { planned: 'ok', not_ready: 'warn', invalid: 'bad' }
const STATUS_TITLE: Record<PlanningStatus, string> = {
  planned: 'Plan ready: check it, then run it',
  not_ready: 'Nothing was planned',
  invalid: 'The AI could not produce a valid plan; nothing will run',
}

function PreviewResult({ preview, busy, onRun }: { preview: PlanningResponse; busy: Busy; onRun: () => void }) {
  const cost = planningCost(preview.understanding, preview.attempts)
  const rejected = preview.attempts.filter((attempt) => !attempt.valid)

  return (
    <div className="preview">
      <div className={`banner ${STATUS_TONE[preview.status]}`}>
        <h2>{STATUS_TITLE[preview.status]}</h2>
        <p>{preview.message}</p>
        {preview.status === 'planned' && (
          <div className="actions">
            <button type="button" onClick={onRun} disabled={busy !== null || !preview.preview_id}>
              {busy === 'running' ? 'Starting…' : 'Run this plan'}
            </button>
            <span className="small">
              {preview.preview_id
                ? 'Runs exactly the plan below. The AI is not asked again.'
                : 'This preview can no longer be run. Preview the request again.'}
            </span>
          </div>
        )}
      </div>

      <Understanding understanding={preview.understanding} />

      {preview.errors.length > 0 && (
        <section className="card">
          <h2>Why the plan was rejected</h2>
          <IssueList issues={preview.errors} />
        </section>
      )}

      {preview.plan && <PlanView plan={preview.plan} />}

      <p className="muted small cost">
        {cost.model && <>Model {cost.model} · </>}
        {preview.attempts.length > 0 && (
          <>
            planned in {preview.attempts.length} attempt{preview.attempts.length > 1 ? 's' : ''} ·{' '}
          </>
        )}
        {formatMs(cost.durationMs)} · {formatNumber(cost.tokens)} tokens
      </p>
      {rejected.length > 0 && preview.status === 'planned' && (
        <details className="card">
          <summary>
            {rejected.length} earlier attempt{rejected.length > 1 ? 's were' : ' was'} rejected by the validator and
            repaired
          </summary>
          {rejected.map((attempt) => (
            <div key={attempt.attempt}>
              <h3>Attempt {attempt.attempt}</h3>
              <IssueList issues={attempt.errors} />
            </div>
          ))}
        </details>
      )}
    </div>
  )
}

function IssueList({ issues }: { issues: PlanningResponse['errors'] }) {
  return (
    <ul className="issues">
      {issues.map((issue, index) => (
        <li key={`${issue.code}-${index}`}>
          <code>{issue.code}</code> {issue.step_id && <span className="muted">step {issue.step_id}: </span>}
          {issue.message}
        </li>
      ))}
    </ul>
  )
}

function describe(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 503 || err.status === 429) return `${err.message} The AI service is busy; wait about 30 seconds and try again.`
    return err.message
  }
  return err instanceof Error ? err.message : String(err)
}
