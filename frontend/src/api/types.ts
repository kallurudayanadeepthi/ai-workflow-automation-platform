// Shapes of the backend's JSON answers (see the matching Pydantic models).

export type Role = 'support_agent' | 'support_supervisor' | 'hr_analyst' | 'employee'
export type Domain = 'customer_support' | 'hr_payroll'

// GET /me (backend/app/api/me.py)
export type Me = {
  user_id: string
  display_name: string
  role: Role
  role_description: string
  employee_id: string | null
  domains: Domain[]
  can_approve: Domain[]
  own_runs_only: boolean
}

// GET /demo-users
export type DemoUser = {
  token: string
  display_name: string
  role: Role
}

export const ROLE_LABELS: Record<Role, string> = {
  support_agent: 'Support agent',
  support_supervisor: 'Support supervisor',
  hr_analyst: 'HR analyst',
  employee: 'Employee',
}

export const DOMAIN_LABELS: Record<Domain, string> = {
  customer_support: 'Customer support',
  hr_payroll: 'HR / payroll',
}

// --- natural-language requests (backend/app/api/requests.py) -------------------------------

export type Intent = 'refund_request' | 'replacement_request' | 'payroll_discrepancy' | 'unsupported'
export type RiskLevel = 'low' | 'medium' | 'high'
export type RunStatus = 'running' | 'completed' | 'failed' | 'awaiting_approval' | 'rejected'

export type RequestContext = {
  customer_id?: string
  employee_id?: string
}

export type RequestDetails = {
  customer_id: string | null
  order_id: string | null
  product: string | null
  reason: string | null
  stated_days_since_purchase: number | null
  employee_id: string | null
  month: string | null
}

export type LLMTrace = {
  model: string
  attempts: number
  duration_ms: number
  prompt_tokens: number | null
  completion_tokens: number | null
}

export type RequestUnderstanding = {
  request_text: string // already redacted
  redacted: string[]
  context_conflicts: Record<string, string>
  intent: Intent
  summary: string
  details: RequestDetails
  unsupported_reason: string | null
  extra_months: string[]
  not_handled: string[]
  trace: LLMTrace | null
  domain: Domain | null
  missing_information: string[]
  ready_to_plan: boolean
}

export type Condition = {
  ref: string
  operator: 'equals' | 'not_equals'
  value: boolean | number | string | null
}

export type ValidatedStep = {
  id: string
  tool: string
  purpose: string
  inputs: Record<string, unknown>
  depends_on: string[]
  condition: Condition | null
  requires_approval: boolean
  risk_level: RiskLevel
  permission: string
  idempotent: boolean
  approval_reason: string | null
}

export type ValidatedPlan = {
  goal: string
  domain: Domain
  role: string
  steps: ValidatedStep[]
  stages: string[][]
}

export type ValidationIssue = {
  code: string
  message: string
  step_id: string | null
}

export type PlanningAttempt = {
  attempt: number
  plan: Record<string, unknown>
  valid: boolean
  errors: ValidationIssue[]
  trace: LLMTrace
}

export type PlanningStatus = 'planned' | 'not_ready' | 'invalid'

export type PlanningResponse = {
  status: PlanningStatus
  message: string
  understanding: RequestUnderstanding
  plan: ValidatedPlan | null
  errors: ValidationIssue[]
  attempts: PlanningAttempt[]
  preview_id: string | null
}

// Only the parts the new-request screen needs; the run screen (Part C) has the full shape.
export type RunStarted = {
  run_id: string
  status: RunStatus
  goal: string
}

export type RequestRunResponse = {
  planning: PlanningResponse
  run: RunStarted
}

// --- runs (backend/app/engine/models.py) ------------------------------------------------------

export type StepStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'awaiting_approval' | 'rejected'

export type ApprovalRequest = {
  approval_id: string
  run_id: string
  step_id: string
  tool: string
  purpose: string
  risk_level: string
  reason: string
  requested_at: string
  inputs: Record<string, unknown>
}

export type ApprovalDecision = {
  step_id: string
  decision: 'approved' | 'rejected' | 'expired'
  decided_by: string
  comment: string | null
  decided_at: string
}

export type StepRun = {
  step_id: string
  tool: string
  purpose: string
  status: StepStatus
  resolved_inputs: Record<string, unknown> | null
  output: Record<string, unknown> | null
  error: string | null
  error_retryable: boolean | null
  skip_reason: string | null
  attempts: number
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  approval_request: ApprovalRequest | null
  approval: ApprovalDecision | null
}

export type RunEvent = {
  at: string
  type: string
  step_id: string | null
  tool: string | null
  message: string
}

// How the plan was made (PlanningResult.audit_record in backend/app/planning/planner.py).
export type PlanningRecord = {
  source?: string
  model?: string | null
  attempts?: number
  duration_ms?: number
  prompt_tokens?: number
  completion_tokens?: number
  intent?: string
  summary?: string
  redacted?: string[]
  not_handled?: string[]
  previewed?: boolean
  rejected_attempts?: { attempt: number; errors: ValidationIssue[] }[]
}

export type WorkflowRun = {
  run_id: string
  status: RunStatus
  goal: string
  domain: Domain
  role: Role
  created_at: string
  updated_at: string
  stages: string[][]
  steps: StepRun[]
  events: RunEvent[]
  plan: Record<string, unknown>
  requested_by: string | null
  request_text: string | null
  planning: PlanningRecord | null
}

export type RunSummary = {
  run_id: string
  status: RunStatus
  goal: string
  domain: Domain
  role: Role
  created_at: string
  updated_at: string
  step_counts: Partial<Record<StepStatus, number>>
  requested_by: string | null
  request_text: string | null
}

// --- approvals (backend/app/approvals/models.py) ----------------------------------------------

export type ApprovalStatus = 'pending' | 'approved' | 'rejected' | 'expired'

export type Approval = {
  approval_id: string
  run_id: string
  step_id: string
  tool: string
  domain: Domain
  status: ApprovalStatus
  requested_by: string | null
  requested_at: string
  expires_at: string
  decided_by: string | null
  decided_at: string | null
  comment: string | null
  resumed_at: string | null
  resume_error: string | null
  request: ApprovalRequest
  risk_level: string
  reason: string
  purpose: string
}

export type DecisionOutcome = {
  approval: Approval
  run: WorkflowRun
}
