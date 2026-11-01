import { describe, expect, it } from 'vitest'
import { thinkingLabel, thoughtEnded, thoughtLabel, withThought } from './thoughts'

describe('a thought as it arrives', () => {
  it('opens, then grows', () => {
    const one = withThought([], 'I ')
    const two = withThought(one, 'think')
    expect(two).toHaveLength(1)
    expect(two[0]).toMatchObject({ kind: 'thinking', text: 'I think', open: true })
  })

  it('is closed by what the daemon says it came to', () => {
    const closed = thoughtEnded(withThought([], 'I'), {
      text: 'I think',
      tokens: 90,
      exact: true,
      seconds: 3,
    })
    expect(closed).toEqual([
      { kind: 'thinking', text: 'I think', tokens: 90, exact: true, seconds: 3, open: false },
    ])
  })

  it('starts a new one after a closed one', () => {
    const closed = thoughtEnded(withThought([], 'a'), { text: 'a', tokens: 1 })
    expect(withThought(closed, 'b')).toHaveLength(2)
  })

  it('goes first when nothing streamed, because it came before the words', () => {
    const call = { kind: 'tool_call', id: '1' }
    const [first] = thoughtEnded([call], { text: '', tokens: 50 })
    expect(first.kind).toBe('thinking')
  })
})

describe('the line while it thinks', () => {
  it('counts what has arrived, and says it is an estimate', () => {
    expect(thinkingLabel({ text: 'x'.repeat(4400) }, 6)).toBe('Thinking… 6s · ≈1,100 tokens')
  })

  it('has only the time until the first words of it arrive', () => {
    expect(thinkingLabel({ text: '' }, 0)).toBe('Thinking… 0s')
  })
})

describe('the line a thought leaves', () => {
  it('says how long and how much', () => {
    expect(thoughtLabel({ seconds: 22, tokens: 1240, exact: true })).toBe(
      'Thought for 22s · 1,240 tokens',
    )
  })

  it('marks an estimate', () => {
    expect(thoughtLabel({ seconds: 3, tokens: 90, exact: false })).toBe(
      'Thought for 3s · ≈90 tokens',
    )
  })

  it('has no time in a reopened chat', () => {
    expect(thoughtLabel({ tokens: 90 })).toBe('Thought · 90 tokens')
  })

  it('has no count in a task’s steps', () => {
    expect(thoughtLabel({})).toBe('Thought')
  })
})
