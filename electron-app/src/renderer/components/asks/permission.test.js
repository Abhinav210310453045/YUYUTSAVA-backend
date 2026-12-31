import { describe, expect, it } from 'vitest'
import {
  askedTool,
  coversOf,
  isPermission,
  itemsOf,
  replyFor,
  tickedFirst,
  toolGroups,
} from './permission'

const tool = (name, more = {}) => ({ name, read_only: false, deletes: false, ...more })

describe('a permission question', () => {
  it('is told from a question', () => {
    expect(isPermission({ interrupt_value: { type: 'permission' } })).toBe(true)
    expect(isPermission({ interrupt_value: { type: 'user_question' } })).toBe(false)
    expect(isPermission({})).toBe(false)
  })

  it('says what a remembered yes covers, in the words that will be saved', () => {
    const covers = 'run “npm test” in the sandbox'
    expect(coversOf({ choices: [{ answer: 'approve' }, { answer: 'session', covers }] })).toBe(
      covers,
    )
    expect(coversOf({ choices: [{ answer: 'approve' }] })).toBe('')
  })

  it('offers a server’s other tools, never a deleting one by the bunch', () => {
    const server_tools = [
      tool('get', { read_only: true }),
      tool('list', { read_only: true }),
      tool('create'),
      tool('drop', { deletes: true }),
    ]
    const groups = toolGroups({ server_tools })
    expect(groups.map((g) => g.value)).toEqual(['one', 'read', 'all', 'some'])
    expect(groups[1].tools).toEqual(['get', 'list'])
    expect(groups[2].tools).toEqual(['get', 'list', 'create'])
    expect(toolGroups({}).map((g) => g.value)).toEqual(['one'])
  })

  it('replies with the word, and names the tools when there are several', () => {
    expect(replyFor('session', [])).toBe('session')
    expect(replyFor('reject', ['a'])).toBe('reject')
    expect(JSON.parse(replyFor('project', ['a', 'b']))).toEqual({
      answer: 'project',
      pick: ['a', 'b'],
    })
  })

  it('knows which tool of a server it is about', () => {
    expect(askedTool({ tool: 'github__create__issue' })).toBe('create__issue')
    expect(askedTool({ tool: 'tr_execute' })).toBe('')
  })

  it('ticks what an agent asks for ahead, except what comes with a warning', () => {
    const items = [
      { id: '1', says: 'read files in ~/a', warning: '' },
      { id: '2', says: 'use drop of db', warning: 'db says it can delete' },
    ]
    expect(tickedFirst({ items })).toEqual(['1'])
    expect(itemsOf({})).toEqual([])
  })
})
