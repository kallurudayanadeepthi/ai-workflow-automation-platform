import type { Tone } from '../format'

// The status is always written out; the colour only supports it.
export function StatusBadge({ label, tone }: { label: string; tone: Tone }) {
  return <span className={`badge ${tone}`}>{label}</span>
}
