import { describe, expect, it } from 'vitest'
import { isOver, offers, progress } from './modelTrouble'

const NOW = 1_000_000
const trouble = (more = {}) => ({
  state: 'asking',
  model: { ref: 'vertex/hydrogen', label: 'Gemini 4 Hydrogen' },
  tries: 0,
  next_try: NOW / 1000 + 8,
  trying: false,
  suggestions: [],
  ...more,
})

describe('what is happening with the model', () => {
  it('counts down to the next try', () => {
    expect(progress(trouble(), NOW)).toBe('Trying Gemini 4 Hydrogen again in 8 seconds')
    expect(progress(trouble({ tries: 2 }), NOW + 7000)).toBe(
      'Trying Gemini 4 Hydrogen again in 1 second, try 3',
    )
  })

  it('never counts below one second', () => {
    expect(progress(trouble(), NOW + 60_000)).toContain('in 1 second')
  })

  it('says when it is being asked', () => {
    expect(progress(trouble({ trying: true, next_try: null }), NOW)).toBe(
      'Trying Gemini 4 Hydrogen again',
    )
    expect(progress(trouble({ state: 'switching', trying: true }), NOW)).toBe(
      'Asking Gemini 4 Hydrogen',
    )
  })

  it('says a try was made when it changed nothing', () => {
    expect(progress(trouble({ next_try: null, tries: 1 }), NOW)).toBe(
      'Tried again, with the same result',
    )
    expect(progress(trouble({ next_try: null, tries: 2 }), NOW)).toBe(
      'Tried 2 more times, with the same result',
    )
  })

  it('is quiet when no try is planned', () => {
    expect(progress(trouble({ next_try: null }), NOW)).toBe('')
  })
})

describe('what is offered', () => {
  const a = { ref: 'a', label: 'A', note: 'worked just now' }
  const b = { ref: 'b', label: 'B', note: 'not tried yet' }

  it('is the best one first, and the rest behind it', () => {
    expect(offers(trouble({ suggestions: [a, b] }))).toEqual({ first: a, others: [b] })
    expect(offers(trouble())).toEqual({ first: null, others: [] })
  })

  it('goes when it is over', () => {
    expect(isOver(null)).toBe(true)
    expect(isOver(trouble({ state: 'over' }))).toBe(true)
    expect(isOver(trouble())).toBe(false)
  })
})
