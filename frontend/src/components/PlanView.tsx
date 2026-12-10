// A validated plan: its steps grouped into waves (steps in one wave run in parallel).

import type { Condition, ValidatedPlan, ValidatedStep } from '../api/types'
import { formatValue, isReference, RISK_TONE, sentenceCase } from '../format'

export function PlanView({ plan }: { plan: ValidatedPlan }) {
  const byId = new Map(plan.steps.map((step) => [step.id, step]))
  const approvals = plan.steps.filter((step) => step.requires_approval).length

  return (
    <section className="card" aria-labelledby="plan-heading">
      <h2 id="plan-heading">Proposed plan</h2>
      <p>
        <strong>Goal:</strong> {plan.goal}
      </p>
      <p className="muted">
        {plan.steps.length} steps in {plan.stages.length} waves.{' '}
        {approvals > 0
          ? `${approvals} step${approvals > 1 ? 's' : ''} will wait for a human decision before running.`
          : 'No step needs approval.'}
      </p>

      <ol className="waves">
        {plan.stages.map((stage, index) => (
          <li key={stage.join('-')} className="wave">
            <h3 className="wave-title">
              Wave {index + 1}
              {stage.length > 1 && <span className="muted"> · {stage.length} steps in parallel</span>}
            </h3>
            <div className="wave-steps">
              {stage.map((id) => {
                const step = byId.get(id)
                return step ? <StepCard key={id} step={step} /> : null
              })}
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}

function StepCard({ step }: { step: ValidatedStep }) {
  const inputs = Object.entries(step.inputs)
  return (
    <article className={step.requires_approval ? 'step-card needs-approval' : 'step-card'}>
      <header className="step-card-head">
        <span className="step-id">{step.id}</span>
        <code className="step-tool">{step.tool}</code>
        <span className={`badge ${RISK_TONE[step.risk_level]}`}>{sentenceCase(step.risk_level)} risk</span>
        {step.requires_approval && <span className="badge warn">Needs approval</span>}
      </header>
      {step.purpose && <p className="step-purpose">{step.purpose}</p>}
      {step.condition && <p className="step-condition">Only if {describeCondition(step.condition)}</p>}
      {step.approval_reason && <p className="muted small">Approval: {step.approval_reason}</p>}
      {inputs.length > 0 && (
        <dl className="inputs">
          {inputs.map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd className={isReference(value) ? 'reference' : undefined}>{formatValue(value)}</dd>
            </div>
          ))}
        </dl>
      )}
    </article>
  )
}

function describeCondition(condition: Condition): string {
  const operator = condition.operator === 'equals' ? 'is' : 'is not'
  return `${condition.ref} ${operator} ${formatValue(condition.value)}`
}
