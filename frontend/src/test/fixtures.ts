// Sample backend answers, shaped exactly like the real ones (see src/api/types.ts).

import type {
  Approval,
  DemoUser,
  Me,
  PlanningResponse,
  RequestUnderstanding,
  RunSummary,
  StepRun,
  ValidatedPlan,
  WorkflowRun,
} from '../api/types'

export const DEMO_USERS: DemoUser[] = [
  { token: 'demo-agent-asha', display_name: 'Asha (support agent)', role: 'support_agent' },
  { token: 'demo-supervisor-vikram', display_name: 'Vikram (support supervisor)', role: 'support_supervisor' },
  { token: 'demo-analyst-meera', display_name: 'Meera (HR analyst)', role: 'hr_analyst' },
  { token: 'demo-employee-arjun', display_name: 'Arjun Sharma (employee E102)', role: 'employee' },
]

function me(overrides: Partial<Me> & Pick<Me, 'user_id' | 'display_name' | 'role'>): Me {
  return {
    role_description: 'A demo role.',
    employee_id: null,
    domains: ['customer_support'],
    can_approve: [],
    own_runs_only: false,
    ...overrides,
  }
}

export const ME = {
  asha: me({ user_id: 'agent.asha', display_name: 'Asha (support agent)', role: 'support_agent' }),
  vikram: me({
    user_id: 'supervisor.vikram',
    display_name: 'Vikram (support supervisor)',
    role: 'support_supervisor',
    can_approve: ['customer_support'],
  }),
  meera: me({ user_id: 'analyst.meera', display_name: 'Meera (HR analyst)', role: 'hr_analyst', domains: ['hr_payroll'] }),
  arjun: me({
    user_id: 'employee.arjun',
    display_name: 'Arjun Sharma (employee E102)',
    role: 'employee',
    employee_id: 'E102',
    domains: ['hr_payroll'],
    own_runs_only: true,
  }),
}

export const TOKENS = {
  asha: 'demo-agent-asha',
  vikram: 'demo-supervisor-vikram',
  meera: 'demo-analyst-meera',
  arjun: 'demo-employee-arjun',
}

export function understanding(overrides: Partial<RequestUnderstanding> = {}): RequestUnderstanding {
  return {
    request_text: 'My laptop arrived damaged. I want a refund.',
    redacted: [],
    context_conflicts: {},
    intent: 'refund_request',
    summary: 'Refund for a damaged laptop.',
    details: {
      customer_id: 'C001',
      order_id: null,
      product: 'laptop',
      reason: 'damaged_on_arrival',
      stated_days_since_purchase: 10,
      employee_id: null,
      month: null,
    },
    unsupported_reason: null,
    extra_months: [],
    not_handled: [],
    trace: { model: 'openai/gpt-oss-120b', attempts: 1, duration_ms: 900, prompt_tokens: 800, completion_tokens: 200 },
    domain: 'customer_support',
    missing_information: [],
    ready_to_plan: true,
    ...overrides,
  }
}

export const REFUND_PLAN: ValidatedPlan = {
  goal: 'Refund customer C001 for a damaged laptop',
  domain: 'customer_support',
  role: 'support_agent',
  stages: [['s1'], ['s2', 's3']],
  steps: [
    {
      id: 's1',
      tool: 'find_customer_order',
      purpose: 'Find the order',
      inputs: { customer_id: 'C001', product_hint: 'laptop' },
      depends_on: [],
      condition: null,
      requires_approval: false,
      risk_level: 'low',
      permission: 'orders:read',
      idempotent: true,
      approval_reason: null,
    },
    {
      id: 's2',
      tool: 'issue_refund',
      purpose: 'Pay the refund',
      inputs: { proposal: '$s1.output' },
      depends_on: ['s1'],
      condition: { ref: '$s1.output.eligible', operator: 'equals', value: true },
      requires_approval: true,
      risk_level: 'high',
      permission: 'refunds:issue',
      idempotent: true,
      approval_reason: 'High-risk tool',
    },
    {
      id: 's3',
      tool: 'send_customer_notification',
      purpose: 'Tell the customer',
      inputs: { customer_id: 'C001', message: 'Sorry' },
      depends_on: ['s1'],
      condition: null,
      requires_approval: false,
      risk_level: 'medium',
      permission: 'notifications:send',
      idempotent: false,
      approval_reason: null,
    },
  ],
}

export function planned(overrides: Partial<PlanningResponse> = {}): PlanningResponse {
  return {
    status: 'planned',
    message: 'Plan ready (3 steps, attempt 1)',
    understanding: understanding(),
    plan: REFUND_PLAN,
    errors: [],
    attempts: [
      {
        attempt: 1,
        plan: {},
        valid: true,
        errors: [],
        trace: { model: 'openai/gpt-oss-120b', attempts: 1, duration_ms: 1500, prompt_tokens: 2500, completion_tokens: 400 },
      },
    ],
    preview_id: 'pre_0123456789abcdef',
    ...overrides,
  }
}

export function step(overrides: Partial<StepRun> & Pick<StepRun, 'step_id' | 'tool'>): StepRun {
  return {
    purpose: '',
    status: 'succeeded',
    resolved_inputs: null,
    output: null,
    error: null,
    error_retryable: null,
    skip_reason: null,
    attempts: 1,
    started_at: '2026-01-01T10:00:00+00:00',
    finished_at: '2026-01-01T10:00:01+00:00',
    duration_ms: 120,
    approval_request: null,
    approval: null,
    ...overrides,
  }
}

export function run(overrides: Partial<WorkflowRun> = {}): WorkflowRun {
  return {
    run_id: 'run_0123456789ab',
    status: 'completed',
    goal: 'Check E102 payroll for 2025-12',
    domain: 'hr_payroll',
    role: 'employee',
    created_at: '2026-01-01T10:00:00+00:00',
    updated_at: '2026-01-01T10:00:05+00:00',
    stages: [['s1'], ['s2']],
    steps: [
      step({ step_id: 's1', tool: 'get_payroll_record', output: { net_credited: '70300.00' } }),
      step({
        step_id: 's2',
        tool: 'compare_salary_with_payroll',
        output: { summary: 'E102 was underpaid by INR 14,100.00 in 2025-12.' },
      }),
    ],
    events: [
      { at: '2026-01-01T10:00:00+00:00', type: 'run_started', step_id: null, tool: null, message: 'Run started' },
      { at: '2026-01-01T10:00:05+00:00', type: 'run_finished', step_id: null, tool: null, message: 'Run completed' },
    ],
    plan: {},
    requested_by: 'employee.arjun',
    request_text: 'My December 2025 salary looks low.',
    planning: { source: 'llm', model: 'openai/gpt-oss-120b', attempts: 1, duration_ms: 2400, prompt_tokens: 3300,
      completion_tokens: 400, previewed: true, redacted: [], not_handled: [] },
    ...overrides,
  }
}

export function summary(overrides: Partial<RunSummary> = {}): RunSummary {
  return {
    run_id: 'run_0123456789ab',
    status: 'completed',
    goal: 'Check E102 payroll for 2025-12',
    domain: 'hr_payroll',
    role: 'employee',
    created_at: '2026-01-01T10:00:00+00:00',
    updated_at: '2026-01-01T10:00:05+00:00',
    step_counts: { succeeded: 5 },
    requested_by: 'employee.arjun',
    request_text: 'My December 2025 salary looks low.',
    ...overrides,
  }
}

export function approval(overrides: Partial<Approval> = {}): Approval {
  const inputs = { proposal: { order_id: 'ORD-1001', refund_amount: '72000.00', currency: 'INR' } }
  return {
    approval_id: 'apr_0123456789ab_s5',
    run_id: 'run_0123456789ab',
    step_id: 's5',
    tool: 'issue_refund',
    domain: 'customer_support',
    status: 'pending',
    requested_by: 'agent.asha',
    requested_at: '2026-01-01T10:00:00+00:00',
    expires_at: '2026-01-02T10:00:00+00:00',
    decided_by: null,
    decided_at: null,
    comment: null,
    resumed_at: null,
    resume_error: null,
    request: {
      approval_id: 'apr_0123456789ab_s5',
      run_id: 'run_0123456789ab',
      step_id: 's5',
      tool: 'issue_refund',
      purpose: 'Pay the refund',
      risk_level: 'high',
      reason: 'issue_refund is a high-risk tool',
      requested_at: '2026-01-01T10:00:00+00:00',
      inputs,
    },
    risk_level: 'high',
    reason: 'issue_refund is a high-risk tool',
    purpose: 'Pay the refund',
    ...overrides,
  }
}
