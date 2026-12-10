// Turning backend values into words people read.

import type {
  Intent,
  PlanningAttempt,
  RequestUnderstanding,
  RiskLevel,
  RunStatus,
  StepRun,
  StepStatus,
} from './api/types'

export const INTENT_LABELS: Record<Intent, string> = {
  refund_request: 'Refund request',
  replacement_request: 'Replacement request',
  payroll_discrepancy: 'Payroll discrepancy',
  unsupported: 'Not supported',
}

export const DETAIL_LABELS: Record<string, string> = {
  customer_id: 'Customer',
  order_id: 'Order',
  product: 'Product',
  reason: 'Reason',
  stated_days_since_purchase: 'Days since purchase (as stated)',
  employee_id: 'Employee',
  month: 'Month',
}

export const REDACTION_LABELS: Record<string, string> = {
  EMAIL: 'email address',
  PAN: 'PAN number',
  IFSC: 'IFSC code',
  CARD: 'card number',
  AADHAAR: 'Aadhaar number',
  PHONE: 'phone number',
  BANK_ACCOUNT: 'bank account number',
}

export const RISK_TONE: Record<RiskLevel, 'ok' | 'warn' | 'bad'> = {
  low: 'ok',
  medium: 'warn',
  high: 'bad',
}

// "damaged_on_arrival" -> "damaged on arrival", "issue_refund" -> "issue refund"
export function words(value: string): string {
  return value.replaceAll('_', ' ')
}

export function sentenceCase(value: string): string {
  const text = words(value)
  return text.charAt(0).toUpperCase() + text.slice(1)
}

// Any input value, on one line. References such as $s1.output.order_id stay as they are.
export function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return JSON.stringify(value)
}

export function isReference(value: unknown): boolean {
  return typeof value === 'string' && /^\$s[\w-]+\.output/.test(value)
}

export function formatMs(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

export function formatNumber(n: number): string {
  return n.toLocaleString('en-IN')
}

// Time and tokens across understanding and every planning attempt.
export function planningCost(understanding: RequestUnderstanding, attempts: PlanningAttempt[]) {
  const traces = [understanding.trace, ...attempts.map((a) => a.trace)].filter((t) => t !== null)
  return {
    model: traces.at(-1)?.model ?? null,
    durationMs: traces.reduce((sum, t) => sum + t.duration_ms, 0),
    tokens: traces.reduce((sum, t) => sum + (t.prompt_tokens ?? 0) + (t.completion_tokens ?? 0), 0),
  }
}

// --- runs -----------------------------------------------------------------------------------

export type Tone = 'ok' | 'warn' | 'bad' | 'info' | 'neutral'

export const RUN_STATUS: Record<RunStatus, { label: string; tone: Tone }> = {
  running: { label: 'Running', tone: 'info' },
  completed: { label: 'Completed', tone: 'ok' },
  failed: { label: 'Failed', tone: 'bad' },
  awaiting_approval: { label: 'Waiting for approval', tone: 'warn' },
  rejected: { label: 'Rejected', tone: 'bad' },
}

export const STEP_STATUS: Record<StepStatus, { label: string; tone: Tone }> = {
  pending: { label: 'Not started', tone: 'neutral' },
  running: { label: 'Running', tone: 'info' },
  succeeded: { label: 'Succeeded', tone: 'ok' },
  failed: { label: 'Failed', tone: 'bad' },
  skipped: { label: 'Skipped', tone: 'neutral' },
  awaiting_approval: { label: 'Waiting for approval', tone: 'warn' },
  rejected: { label: 'Rejected', tone: 'bad' },
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

// The run's answer in plain words: the last successful step's summary, email or explanation.
export function runAnswer(steps: StepRun[]): string | null {
  for (const step of [...steps].reverse()) {
    if (step.status !== 'succeeded' || !step.output) continue
    for (const key of ['summary', 'message', 'explanation']) {
      const value = step.output[key]
      if (typeof value === 'string' && value.trim()) return value
    }
  }
  return null
}
