import { describe, expect, it } from 'vitest'
import { chatDetail, chatsShown, chatTitle, historyGroups } from './history'

const NOW = new Date(2026, 9, 31, 15, 0)
const at = (daysAgo, hour = 12) => new Date(2026, 9, 31 - daysAgo, hour).getTime() / 1000
const chat = (extra = {}) => ({
  id: 'a',
  title: 'Trip budget',
  task_preview: 'Flights came to 62%',
  message_count: 4,
  origin: 'ui',
  updated_at: at(0),
  ...extra,
})

describe('historyGroups', () => {
  it('puts each chat in its place on the timeline', () => {
    const groups = historyGroups(
      [
        chat({ id: 'old', updated_at: at(30) }),
        chat({ id: 'week', updated_at: at(5) }),
        chat({ id: 'yest', updated_at: at(1) }),
        chat({ id: 'today', updated_at: at(0) }),
      ],
      NOW,
    )
    expect(groups.map((g) => [g.title, g.sessions[0].id])).toEqual([
      ['Today', 'today'],
      ['Yesterday', 'yest'],
      ['This week', 'week'],
      ['Earlier', 'old'],
    ])
  })

  it('counts yesterday from midnight, not from 24 hours ago', () => {
    const groups = historyGroups([chat({ updated_at: at(1, 23) })], NOW)
    expect(groups[0].title).toBe('Yesterday')
    const late = historyGroups([chat({ updated_at: at(0, 0) })], NOW)
    expect(late[0].title).toBe('Today')
  })

  it('sorts newest first and leaves out empty groups', () => {
    const groups = historyGroups(
      [chat({ id: 'early', updated_at: at(0, 9) }), chat({ id: 'late', updated_at: at(0, 14) })],
      NOW,
    )
    expect(groups).toHaveLength(1)
    expect(groups[0].sessions.map((s) => s.id)).toEqual(['late', 'early'])
  })
})

describe('chatsShown', () => {
  it('hides chats that never started and other surfaces', () => {
    const rows = [chat(), chat({ message_count: 0 }), chat({ origin: 'tinker' })]
    expect(chatsShown(rows)).toHaveLength(1)
  })

  it('filters by where the chat happened', () => {
    const rows = [chat(), chat({ origin: 'voice' }), chat({ origin: 'cli' })]
    expect(chatsShown(rows, 'voice').map((s) => s.origin)).toEqual(['voice'])
  })

  it('searches titles and previews, ignoring case', () => {
    const rows = [chat(), chat({ title: 'Reading list', task_preview: 'Papers' })]
    expect(chatsShown(rows, 'all', 'FLIGHTS')).toHaveLength(1)
    expect(chatsShown(rows, 'all', 'reading')).toHaveLength(1)
    expect(chatsShown(rows, 'all', 'nothing')).toHaveLength(0)
  })
})

describe('naming a chat', () => {
  it('prefers the title, then the preview', () => {
    expect(chatTitle(chat())).toBe('Trip budget')
    expect(chatTitle(chat({ title: '' }))).toBe('Flights came to 62%')
  })

  it('never shows the placeholder a terminal chat stores', () => {
    const blank = chat({ title: '', task_preview: '(interactive chat)' })
    expect(chatTitle(blank)).toBe('Untitled chat')
    expect(chatDetail(blank)).toBe('')
  })

  it('does not say the same thing twice', () => {
    expect(chatDetail(chat())).toBe('Flights came to 62%')
    expect(chatDetail(chat({ title: '' }))).toBe('')
  })
})
