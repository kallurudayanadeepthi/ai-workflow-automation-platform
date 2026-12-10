// One run: its answer, every step (grouped into the waves the engine ran),
// the audit timeline and how the plan was made.

import { useEffect, useState } from 'react'

import { api, ApiError } from '../api/client'
import { DOMAIN_LABELS, ROLE_LABELS, type PlanningRecord, type StepRun, type WorkflowRun } from '../api/types'
import { KeyInputs } from '../components/KeyInputs'
import { StatusBadge } from '../components/StatusBadge'
import { ErrorMessage, Loading } from '../components/Status'
import {
  formatDateTime,
  formatMs,
  formatNumber,
  formatTime,
  REDACTION_LABELS,
  RUN_STATUS,
  runAnswer,
  sentenceCase,
  STEP_STATUS,
} from '../format'
import { href } from '../router'
import { useSignedIn } from '../session/session'

const REFRESH_MS = 4000 // while the run is still moving

export function RunPage({ runId }: { runId: string }) {
  const { token } = useSignedIn()
  const [run, setRun] = useState<WorkflowRun | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const [reloads, setReloads] = useState(0) // bump to fetch the run again

  useEffect(() => {
    const controller = new AbortController()
    api<WorkflowRun>(`/runs/${encodeURIComponent(runId)}`, { token, signal: controller.signal })
      .then((next) => {
        setRun(next)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err instanceof Error ? err : new Error(String(err)))
      })
    return () => controller.abort()
  }, [runId, token, reloads])

  // Keep a run that is running or waiting for approval up to date.
  const live = run?.status === 'running' || run?.status === 'awaiting_approval'
  useEffect(() => {
    if (!live) return
    const timer = window.setInterval(() => setReloads((n) => n + 1), REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [live])

  const reload = () => setReloads((n) => n + 1)

  if (error instanceof ApiError && error.status === 404) {
    return (
      <section>
        <BackLink />
        <h1>Run not found</h1>
        <p>
          There is no run <code>{runId}</code> that you are allowed to see.
        </p>
      </section>
    )
  }
  if (!run) {
    return error ? <ErrorMessage message={error.message} onRetry={reload} /> : <Loading label="Loading the run…" />
  }

  return (
    <article className="run">
      <BackLink />
      <RunHeader run={run} live={live} />
      {error && <ErrorMessage message={`Could not refresh: ${error.message}`} />}
      <Outcome run={run} />
      <Steps run={run} />
      <div className="run-columns">
        <Timeline run={run} />
        <PlanningCard planning={run.planning} />
      </div>
    </article>
  )
}

function BackLink() {
  return (
    <p className="back">
      <a href={href.runs}>← All runs</a>
    </p>
  )
}

function RunHeader({ run, live }: { run: WorkflowRun; live: boolean }) {
  return (
    <header className="run-header">
      <div className="run-title">
        <h1>{run.goal}</h1>
        <StatusBadge {...RUN_STATUS[run.status]} />
      </div>
      {run.request_text && <blockquote className="request-quote">“{run.request_text}”</blockquote>}
      <dl className="facts">
        <div>
          <dt>Run</dt>
          <dd>
            <code>{run.run_id}</code>
          </dd>
        </div>
        <div>
          <dt>Started by</dt>
          <dd>
            {run.requested_by ?? '—'} ({ROLE_LABELS[run.role] ?? run.role})
          </dd>
        </div>
        <div>
          <dt>Area</dt>
          <dd>{DOMAIN_LABELS[run.domain] ?? run.domain}</dd>
        </div>
        <div>
          <dt>Started</dt>
          <dd>{formatDateTime(run.created_at)}</dd>
        </div>
        <div>
          <dt>Last change</dt>
          <dd>{formatDateTime(run.updated_at)}</dd>
        </div>
      </dl>
      {live && (
        <p className="muted small" role="status">
          This page refreshes itself every few seconds until the run finishes.
        </p>
      )}
    </header>
  )
}

// The one thing a reader wants first: the answer, what it is waiting for, or what went wrong.
function Outcome({ run }: { run: WorkflowRun }) {
  const { me } = useSignedIn()
  const waiting = run.steps.find((step) => step.status === 'awaiting_approval')
  const failed = run.steps.filter((step) => step.status === 'failed')
  const rejected = run.steps.find((step) => step.status === 'rejected')

  if (run.status === 'awaiting_approval' && waiting) {
    const request = waiting.approval_request
    const canDecide = me.can_approve.includes(run.domain) && run.requested_by !== me.user_id
    return (
      <section className="banner warn">
        <h2>
          Waiting for a human decision on step {waiting.step_id}: <code>{waiting.tool}</code>
        </h2>
        {request && <p>{request.reason}</p>}
        {request && <KeyInputs inputs={request.inputs} />}
        <p>
          {canDecide ? (
            <a href={href.approvals}>Review it in Approvals →</a>
          ) : run.requested_by === me.user_id && me.can_approve.includes(run.domain) ? (
            'You started this run, so another reviewer must decide (four-eyes rule).'
          ) : (
            'A reviewer with approval rights must decide. Nothing after this step runs until then.'
          )}
        </p>
      </section>
    )
  }
  if (run.status === 'completed') {
    const answer = runAnswer(run.steps)
    return (
      <section className="banner ok">
        <h2>Result</h2>
        <p>{answer ?? 'The run finished. See the steps below for each result.'}</p>
      </section>
    )
  }
  if (run.status === 'failed') {
    return (
      <section className="banner bad">
        <h2>The run stopped because a step failed</h2>
        <ul className="issues">
          {failed.map((step) => (
            <li key={step.step_id}>
              Step {step.step_id} <code>{step.tool}</code>: {step.error}
            </li>
          ))}
        </ul>
        <p className="small">Steps that had not run yet were skipped. Nothing after the failure was done.</p>
      </section>
    )
  }
  if (run.status === 'rejected') {
    const decision = rejected?.approval
    return (
      <section className="banner bad">
        <h2>{decision?.decision === 'expired' ? 'The approval expired' : 'A reviewer rejected this run'}</h2>
        {rejected && (
          <p>
            Step {rejected.step_id} <code>{rejected.tool}</code> did not run.
            {decision && ` ${decision.decided_by}: “${decision.comment ?? 'no comment'}”`}
          </p>
        )}
      </section>
    )
  }
  return null
}

function Steps({ run }: { run: WorkflowRun }) {
  const byId = new Map(run.steps.map((step) => [step.step_id, step]))
  return (
    <section className="card" aria-labelledby="steps-heading">
      <h2 id="steps-heading">Steps</h2>
      <ol className="waves">
        {run.stages.map((stage, index) => (
          <li key={stage.join('-')} className="wave">
            <h3 className="wave-title">
              Wave {index + 1}
              {stage.length > 1 && <span className="muted"> · {stage.length} steps in parallel</span>}
            </h3>
            <div className="wave-steps">
              {stage.map((id) => {
                const step = byId.get(id)
                return step ? <StepRunCard key={id} step={step} /> : null
              })}
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}

function StepRunCard({ step }: { step: StepRun }) {
  const status = STEP_STATUS[step.status]
  return (
    <article className={`step-card status-${status.tone}`}>
      <header className="step-card-head">
        <span className="step-id">{step.step_id}</span>
        <code className="step-tool">{step.tool}</code>
        <StatusBadge {...status} />
      </header>
      {step.purpose && <p className="step-purpose">{step.purpose}</p>}
      <p className="muted small">
        {step.duration_ms !== null && formatMs(step.duration_ms)}
        {step.attempts > 1 && ` · ${step.attempts} attempts`}
      </p>
      {step.error && <p className="step-error">{step.error}</p>}
      {step.skip_reason && <p className="muted small">{step.skip_reason}</p>}
      {step.approval && (
        <p className="small">
          <strong>{sentenceCase(step.approval.decision)}</strong> by {step.approval.decided_by},{' '}
          {formatDateTime(step.approval.decided_at)}
          {step.approval.comment && `: “${step.approval.comment}”`}
        </p>
      )}
      {(step.resolved_inputs || step.output) && (
        <details className="step-details">
          <summary>Inputs and output</summary>
          {step.resolved_inputs && <Json label="Inputs" value={step.resolved_inputs} />}
          {step.output && <Json label="Output" value={step.output} />}
        </details>
      )}
    </article>
  )
}

function Json({ label, value }: { label: string; value: unknown }) {
  return (
    <>
      <h4>{label}</h4>
      <pre className="json">{JSON.stringify(value, null, 2)}</pre>
    </>
  )
}

function Timeline({ run }: { run: WorkflowRun }) {
  return (
    <section className="card" aria-labelledby="timeline-heading">
      <h2 id="timeline-heading">Audit timeline</h2>
      <ol className="timeline">
        {run.events.map((event, index) => (
          <li key={`${event.at}-${index}`}>
            <time dateTime={event.at}>{formatTime(event.at)}</time>
            <span className="timeline-type">{sentenceCase(event.type)}</span>
            <span>{event.message}</span>
          </li>
        ))}
      </ol>
    </section>
  )
}

function PlanningCard({ planning }: { planning: PlanningRecord | null }) {
  if (!planning || planning.source !== 'llm') {
    return (
      <section className="card">
        <h2>How the plan was made</h2>
        <p>Written by hand and sent to the API (POST /runs). It passed the same validator as AI plans.</p>
      </section>
    )
  }
  const tokens = (planning.prompt_tokens ?? 0) + (planning.completion_tokens ?? 0)
  const rejected = planning.rejected_attempts ?? []
  return (
    <section className="card">
      <h2>How the plan was made</h2>
      <dl className="facts single">
        <div>
          <dt>Planned by</dt>
          <dd>
            AI model {planning.model ?? '—'}, {planning.attempts ?? 1} attempt{(planning.attempts ?? 1) > 1 ? 's' : ''}
          </dd>
        </div>
        <div>
          <dt>Cost</dt>
          <dd>
            {formatMs(planning.duration_ms ?? 0)} · {formatNumber(tokens)} tokens
          </dd>
        </div>
        <div>
          <dt>Reviewed before running</dt>
          <dd>{planning.previewed ? 'Yes: the previewed plan ran unchanged' : 'No: planned and run in one step'}</dd>
        </div>
        {planning.summary && (
          <div>
            <dt>The AI’s summary</dt>
            <dd>{planning.summary}</dd>
          </div>
        )}
        {(planning.redacted ?? []).length > 0 && (
          <div>
            <dt>Removed before the AI saw it</dt>
            <dd>{planning.redacted?.map((kind) => REDACTION_LABELS[kind] ?? kind).join(', ')}</dd>
          </div>
        )}
        {(planning.not_handled ?? []).length > 0 && (
          <div>
            <dt>Not done by this platform</dt>
            <dd>{planning.not_handled?.join('; ')}</dd>
          </div>
        )}
      </dl>
      {rejected.length > 0 && (
        <details>
          <summary>{rejected.length} attempt(s) rejected by the validator</summary>
          <ul className="issues">
            {rejected.flatMap((attempt) =>
              attempt.errors.map((issue, index) => (
                <li key={`${attempt.attempt}-${index}`}>
                  Attempt {attempt.attempt}: <code>{issue.code}</code> {issue.message}
                </li>
              )),
            )}
          </ul>
        </details>
      )}
    </section>
  )
}
