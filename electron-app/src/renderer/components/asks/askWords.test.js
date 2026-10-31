import { describe, expect, it } from 'vitest'
import { askerOf, askHeadline, askSummary, isQuestion, optionWords, prettyBody } from './askWords'

const question = { interrupt_value: { type: 'user_question', question: 'Which one?' } }
const permission = { interrupt_value: { type: 'permission_request', command: 'rm a.txt' } }

describe('wording an ask', () => {
  it('tells a question from a request for permission', () => {
    expect(isQuestion(question)).toBe(true)
    expect(isQuestion(permission)).toBe(false)
    expect(askHeadline(question)).toBe('An agent has a question')
    expect(askHeadline(permission)).toBe('An agent needs your permission')
  })

  it('keeps every consent choice, in plain words', () => {
    expect(optionWords('approve').label).toBe('Allow once')
    expect(optionWords('session').label).toBe('Allow for this chat')
    expect(optionWords('project').label).toBe('Allow for this project')
    expect(optionWords('reject').affirmative).toBe(false)
  })

  it('takes an option it does not know as it comes', () => {
    expect(optionWords('Retailer listings')).toEqual({
      label: 'Retailer listings',
      affirmative: false,
    })
  })

  it('names who is asking', () => {
    expect(askerOf({ agent_label: 'Research' })).toBe('Research')
    expect(askerOf({ surface: 'background' })).toBe('A background task')
    expect(askerOf({})).toBe('An agent')
  })

  it('sums up what is at stake', () => {
    expect(askSummary(question)).toBe('Which one?')
    expect(askSummary(permission)).toBe('rm a.txt')
    expect(
      askSummary({
        interrupt_value: { type: 'task_runner_permission', operation: 'write', paths: ['a', 'b'] },
      }),
    ).toBe('WRITE a +1 more')
    expect(askSummary({ body: 'first\nsecond' })).toBe('first')
  })

  it('indents a raw blob', () => {
    expect(prettyBody('{"a":1}')).toContain('\n')
    expect(prettyBody('plain')).toBe('plain')
    expect(prettyBody(null)).toBe('')
  })
})
