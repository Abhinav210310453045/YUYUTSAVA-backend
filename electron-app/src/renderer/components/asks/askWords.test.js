import { describe, expect, it } from 'vitest'
import {
  askerOf,
  askHeadline,
  askSummary,
  askTitle,
  isQuestion,
  optionWords,
  prettyBody,
} from './askWords'

const question = { interrupt_value: { type: 'user_question', question: 'Which one?' } }
const permission = {
  interrupt_value: {
    type: 'permission',
    title: 'Run a command on your computer',
    lines: [{ label: 'Command', text: 'rm a.txt\necho done', block: true }],
  },
}

describe('wording an ask', () => {
  it('tells a question from a request for permission', () => {
    expect(isQuestion(question)).toBe(true)
    expect(isQuestion(permission)).toBe(false)
    expect(askHeadline(question)).toBe('An agent has a question')
    expect(askHeadline(permission)).toBe('An agent needs your permission')
  })

  it('titles a permission plainly, and a question as the agent side gave it', () => {
    expect(askTitle(permission)).toBe('Run a command on your computer?')
    expect(askTitle({ ...question, title: 'A question for you' })).toBe('A question for you')
    expect(askTitle(question)).toBe('A question for you')
  })

  it('keeps every consent choice, in plain words', () => {
    expect(optionWords('approve').label).toBe('Allow once')
    expect(optionWords('session').label).toBe('Allow in this chat')
    expect(optionWords('project').label).toBe('Always in this project')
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
    expect(askSummary({ body: 'first\nsecond' })).toBe('first')
  })

  it('indents a raw blob', () => {
    expect(prettyBody('{"a":1}')).toBe('A: 1')
    expect(prettyBody('plain')).toBe('plain')
    expect(prettyBody(null)).toBe('')
  })
})
