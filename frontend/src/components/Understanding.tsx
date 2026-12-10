// What the AI understood from the request, and what our own rules decided about it.

import type { RequestUnderstanding } from '../api/types'
import { DETAIL_LABELS, INTENT_LABELS, REDACTION_LABELS, sentenceCase } from '../format'

export function Understanding({ understanding: u }: { understanding: RequestUnderstanding }) {
  const details = Object.entries(u.details).filter(([, value]) => value !== null)
  const conflicts = Object.entries(u.context_conflicts)

  return (
    <section className="card" aria-labelledby="understood-heading">
      <h2 id="understood-heading">What the AI understood</h2>
      <p>
        <span className={u.intent === 'unsupported' ? 'badge warn' : 'badge info'}>{INTENT_LABELS[u.intent]}</span>{' '}
        {u.summary}
      </p>
      {u.unsupported_reason && <p className="muted">Why: {u.unsupported_reason}</p>}

      {details.length > 0 && (
        <dl className="facts">
          {details.map(([name, value]) => (
            <div key={name}>
              <dt>{DETAIL_LABELS[name] ?? sentenceCase(name)}</dt>
              <dd>{name === 'reason' ? sentenceCase(String(value)) : String(value)}</dd>
            </div>
          ))}
        </dl>
      )}

      <ul className="flags">
        {u.redacted.length > 0 && (
          <li className="flag ok">
            <strong>Personal data removed before the AI saw it:</strong>{' '}
            {u.redacted.map((kind) => REDACTION_LABELS[kind] ?? kind).join(', ')}.
          </li>
        )}
        {conflicts.map(([name, value]) => (
          <li key={name} className="flag warn">
            <strong>The text names a different {DETAIL_LABELS[name]?.toLowerCase() ?? name}:</strong> {value}. Your
            sign-in or screen decides, not the text.
          </li>
        ))}
        {u.missing_information.length > 0 && (
          <li className="flag warn">
            <strong>Missing:</strong> {u.missing_information.join(', ')}.
          </li>
        )}
        {u.extra_months.length > 0 && (
          <li className="flag warn">
            <strong>More than one month:</strong> {[u.details.month, ...u.extra_months].join(', ')}. Ask about one
            month at a time.
          </li>
        )}
        {u.not_handled.length > 0 && (
          <li className="flag warn">
            <strong>This platform will not do:</strong> {u.not_handled.join('; ')}.
          </li>
        )}
      </ul>
    </section>
  )
}
