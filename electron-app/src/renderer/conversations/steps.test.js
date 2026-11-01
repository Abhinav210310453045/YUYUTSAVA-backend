import { describe, expect, it } from 'vitest'
import { stepProgress, stepsOf } from './steps'

const list = {
  todos: [
    { content: 'Read the log', status: 'completed' },
    { content: 'Fix the bug', status: 'in_progress' },
    { content: 'Run the tests', status: 'pending' },
  ],
}

describe('the list of steps', () => {
  it('says what state each step is in', () => {
    expect(stepsOf(list).map((s) => s.state)).toEqual(['done', 'current', 'todo'])
  })

  it('copes with a list that is not there', () => {
    expect(stepsOf({})).toEqual([])
    expect(stepProgress([])).toEqual({ done: 0, total: 0, now: '' })
  })
})

describe('how far along it is', () => {
  it('counts what is done, and names what it is on', () => {
    expect(stepProgress(stepsOf(list))).toEqual({ done: 1, total: 3, now: 'Fix the bug' })
  })

  it('names the next step when none is in hand', () => {
    const steps = stepsOf({ todos: [{ content: 'A', status: 'completed' }, { content: 'B' }] })
    expect(stepProgress(steps).now).toBe('B')
  })

  it('names the last step once all are done', () => {
    const steps = stepsOf({ todos: [{ content: 'A', status: 'completed' }] })
    expect(stepProgress(steps)).toEqual({ done: 1, total: 1, now: 'A' })
  })
})
