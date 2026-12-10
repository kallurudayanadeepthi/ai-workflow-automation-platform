import { formatValue, sentenceCase } from '../format'

const KEY_FIELDS = ['refund_amount', 'amount', 'currency', 'order_id', 'customer_id', 'product_name', 'reason']

// For a refund the important numbers sit inside the proposal: show those first.
export function KeyInputs({ inputs }: { inputs: Record<string, unknown> }) {
  const flat: Record<string, unknown> = { ...inputs }
  for (const value of Object.values(inputs)) {
    if (value && typeof value === 'object' && !Array.isArray(value)) Object.assign(flat, value)
  }
  const shown = KEY_FIELDS.filter((key) => flat[key] !== undefined && flat[key] !== null)
  if (shown.length === 0) return null
  return (
    <dl className="facts">
      {shown.map((key) => (
        <div key={key}>
          <dt>{sentenceCase(key)}</dt>
          <dd>{formatValue(flat[key])}</dd>
        </div>
      ))}
    </dl>
  )
}
