import { describe, expect, it, vi } from 'vitest'

vi.mock('../../api/models', () => ({ setSessionThinking: vi.fn(), getSessionModels: vi.fn() }))
vi.mock('../../hooks/useModels', () => ({ useModels: () => ({ status: null }) }))

const { LEVELS, levelNote } = await import('./ThinkTile')

describe('the Thinking list', () => {
  it('is the same five levels on every model', () => {
    expect(LEVELS.map((l) => l.id)).toEqual(['off', 'low', 'medium', 'high', 'max'])
  })
})

describe('what a level means on a model', () => {
  const flash = {
    stops: false,
    applied: { off: 'minimal', low: 'low', medium: 'medium', high: 'high', max: 'high' },
  }

  it('says when Max is a word of its own', () => {
    expect(levelNote(flash, 'max')).toBe('This model calls it high')
  })

  it('says nothing when the name is the same', () => {
    expect(levelNote(flash, 'medium')).toBe('')
  })

  it('does not claim an Off it cannot do', () => {
    expect(levelNote(flash, 'off')).toBe('This model always thinks a little')
  })

  it('shows no token budgets, which mean nothing to a person', () => {
    expect(levelNote({ stops: true, applied: { low: '2048' } }, 'low')).toBe('')
  })
})
