// Approvals inbox: steps paused for a human decision.
//
// Approve: the step runs (exactly once) and the run continues.
// Reject: the step never runs; a reason is required.
// The server enforces every rule (reviewer role, four-eyes, expiry, decided once);
// this screen explains them up front.

import { useEffect, useState } from 'react'

import { api } from '../api/client'
import type { Approval, ApprovalStatus, DecisionOutcome } from '../api/types'
import { KeyInputs } from '../components/KeyInputs'
import { StatusBadge } from '../components/StatusBadge'
import { ErrorMessage, Loading } from '../components/Status'
import { formatDateTime, RISK_TONE, RUN_STATUS, sentenceCase, type Tone } from '../format'
import { href } from '../router'
import { useSignedIn } from '../session/session'

const FILTERS: (ApprovalStatus | 'all')[] = ['pending', 'approved', 'rejected', 'expired', 'all']

const APPROVAL_STATUS: Record<ApprovalStatus, { label: string; tone: Tone }> = {
  pending: { label: 'Waiting for you', tone: 'warn' },
  approved: { label: 'Approved', tone: 'ok' },
  rejected: { label: 'Rejected', tone: 'bad' },
  expired: { label: 'Expired', tone: 'neutral' },
}

export function ApprovalsPage() {
  const { token, me } = useSignedIn()
  const [filter, setFilter] = useState<ApprovalStatus | 'all'>('pending')
  const [approvals, setApprovals] = useState<Approval[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reloads, setReloads] = useState(0)

  useEffect(() => {
    if (me.can_approve.length === 0) return
    const controller = new AbortController()
    const query = filter === 'all' ? '' : `?status=${filter}`
    api<Approval[]>(`/approvals${query}`, { token, signal: controller.signal })
      .then((list) => {
        setApprovals(list)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : String(err))
      })
    return () => controller.abort()
  }, [token, filter, reloads, me.can_approve.length])

  if (me.can_approve.length === 0) {
    return (
      <section>
        <h1>Approvals</h1>
        <p className="notice">Your role cannot approve steps. Sign in as a support supervisor to approve.</p>
      </section>
    )
  }

  const reload = () => setReloads((n) => n + 1)

  return (
    <section>
      <h1>Approvals</h1>
      <p className="lede">
        High-risk steps (refunds, replacements) wait here for a person. Approve and the step runs, exactly once.
        Reject and it never runs. You cannot approve a run you started yourself.
      </p>

      <div className="toolbar">
        <label htmlFor="approval-filter" className="small">
          Show
        </label>
        <select
          id="approval-filter"
          value={filter}
          onChange={(event) => {
            setFilter(event.target.value as ApprovalStatus | 'all')
            setApprovals(null)
          }}
        >
          {FILTERS.map((value) => (
            <option key={value} value={value}>
              {value === 'all' ? 'All' : APPROVAL_STATUS[value].label}
            </option>
          ))}
        </select>
        <button type="button" className="secondary" onClick={reload}>
          Refresh
        </button>
      </div>

      {error && <ErrorMessage message={error} onRetry={reload} />}
      {approvals === null && !error && <Loading />}
      {approvals !== null && approvals.length === 0 && (
        <p className="placeholder">
          {filter === 'pending' ? 'Nothing is waiting for a decision.' : 'No approvals to show.'}
        </p>
      )}
      <div className="approval-list">
        {approvals?.map((approval) => (
          <ApprovalCard key={approval.approval_id} approval={approval} onDecided={reload} />
        ))}
      </div>
    </section>
  )
}

function ApprovalCard({ approval, onDecided }: { approval: Approval; onDecided: () => void }) {
  const { token, me } = useSignedIn()
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState<'approve' | 'reject' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [outcome, setOutcome] = useState<DecisionOutcome | null>(null)

  const own = approval.requested_by === me.user_id
  const pending = approval.status === 'pending' && outcome === null
  const reasonGiven = comment.trim().length >= 3

  async function decide(decision: 'approve' | 'reject') {
    setBusy(decision)
    setError(null)
    try {
      const result = await api<DecisionOutcome>(`/approvals/${approval.approval_id}/decision`, {
        token,
        method: 'POST',
        body: { decision, comment: comment.trim() || null },
      })
      setOutcome(result)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(null)
    }
  }

  const shown = outcome?.approval ?? approval
  return (
    <article className={pending ? 'card approval-card pending' : 'card approval-card'}>
      <header className="approval-head">
        <div>
          <h2>
            <code>{approval.tool}</code> · step {approval.step_id}
          </h2>
          <p className="muted small">
            Requested by {approval.requested_by ?? '—'} · {formatDateTime(approval.requested_at)} ·{' '}
            <a href={href.run(approval.run_id)}>open run {approval.run_id}</a>
          </p>
        </div>
        <div className="approval-badges">
          {approval.risk_level && (
            <StatusBadge
              label={`${sentenceCase(approval.risk_level)} risk`}
              tone={RISK_TONE[approval.risk_level as keyof typeof RISK_TONE] ?? 'neutral'}
            />
          )}
          <StatusBadge {...APPROVAL_STATUS[shown.status]} />
        </div>
      </header>

      {approval.purpose && <p className="approval-purpose">{approval.purpose}</p>}
      {approval.reason && <p className="muted">Why it needs approval: {approval.reason}</p>}
      <KeyInputs inputs={approval.request.inputs} />
      <details className="step-details">
        <summary>Exact inputs that will run</summary>
        <pre className="json">{JSON.stringify(approval.request.inputs, null, 2)}</pre>
      </details>

      {pending && (
        <div className="decision">
          {own ? (
            <p className="notice">You started this run, so another reviewer must decide (four-eyes principle).</p>
          ) : (
            <>
              <p className="muted small">Expires {formatDateTime(approval.expires_at)}; after that it is closed as rejected.</p>
              <label htmlFor={`comment-${approval.approval_id}`} className="field-label">
                Comment <span className="muted small">(required to reject)</span>
              </label>
              <textarea
                id={`comment-${approval.approval_id}`}
                rows={2}
                maxLength={1000}
                value={comment}
                onChange={(event) => setComment(event.target.value)}
                placeholder="e.g. Photos confirm the damage"
              />
              <div className="actions">
                <button type="button" onClick={() => void decide('approve')} disabled={busy !== null}>
                  {busy === 'approve' ? 'Approving…' : 'Approve'}
                </button>
                <button
                  type="button"
                  className="danger"
                  onClick={() => void decide('reject')}
                  disabled={busy !== null || !reasonGiven}
                  title={reasonGiven ? undefined : 'Write a reason first'}
                >
                  {busy === 'reject' ? 'Rejecting…' : 'Reject'}
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {error && <ErrorMessage message={error} onRetry={onDecided} />}

      {outcome && (
        <div className={`banner ${outcome.approval.status === 'approved' ? 'ok' : 'bad'}`}>
          <p>
            <strong>{sentenceCase(outcome.approval.status)}.</strong> The run is now{' '}
            <strong>{RUN_STATUS[outcome.run.status].label.toLowerCase()}</strong>.{' '}
            <a href={href.run(outcome.run.run_id)}>Open the run</a> ·{' '}
            <button type="button" className="link-button" onClick={onDecided}>
              Back to the list
            </button>
          </p>
        </div>
      )}

      {!pending && !outcome && shown.decided_by && (
        <p className="small">
          {sentenceCase(shown.status)} by {shown.decided_by}
          {shown.decided_at && `, ${formatDateTime(shown.decided_at)}`}
          {shown.comment && `: “${shown.comment}”`}
          {shown.resume_error && <span className="field-error"> · The run could not continue: {shown.resume_error}</span>}
        </p>
      )}
    </article>
  )
}
