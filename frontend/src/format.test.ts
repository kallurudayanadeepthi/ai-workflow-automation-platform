import { describe, expect, it } from 'vitest'

import { formatMs, isReference, planningCost, runAnswer, sentenceCase } from './format'
import { planned, step, understanding } from './test/fixtures'

describe('runAnswer', () => {
  it('uses the last successful step that has something to say', () => {
    const steps = [
      step({ step_id: 's1', tool: 'compare', output: { summary: 'Underpaid by INR 14,100.00' } }),
      step({ step_id: 's2', tool: 'send', output: { message: 'We are sorry.' } }),
      step({ step_id: 's3', tool: 'later', status: 'skipped' }),
    ]
    expect(runAnswer(steps)).toBe('We are sorry.')
  })

  it('has no answer when nothing succeeded with a text', () => {
    expect(runAnswer([step({ step_id: 's1', tool: 'x', output: { amount: 5 } })])).toBeNull()
    expect(runAnswer([step({ step_id: 's1', tool: 'x', status: 'failed', output: { summary: 'no' } })])).toBeNull()
  })
})

describe('planningCost', () => {
  it('adds up understanding and every planning attempt', () => {
    const response = planned()
    expect(planningCost(response.understanding, response.attempts)).toEqual({
      model: 'openai/gpt-oss-120b',
      durationMs: 2400,
      tokens: 3900,
    })
  })

  it('copes with an understanding that has no trace', () => {
    expect(planningCost(understanding({ trace: null }), [])).toEqual({ model: null, durationMs: 0, tokens: 0 })
  })
})

describe('small helpers', () => {
  it('spots references to earlier steps', () => {
    expect(isReference('$s1.output.order_id')).toBe(true)
    expect(isReference('Order $s1.output.order_id is late')).toBe(false)
    expect(isReference(42)).toBe(false)
  })

  it('formats words and durations', () => {
    expect(sentenceCase('damaged_on_arrival')).toBe('Damaged on arrival')
    expect(formatMs(850)).toBe('850 ms')
    expect(formatMs(2400)).toBe('2.4 s')
  })
})
