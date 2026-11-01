import { describe, expect, it } from 'vitest'
import { COMMANDS, parseCommand, suggestions } from './commands'

const values = (list) => list.map((item) => item.value)

describe('the list', () => {
  it('shows every command on a bare slash', () => {
    expect(suggestions('/')).toHaveLength(COMMANDS.length)
  })

  it('narrows as you type', () => {
    expect(values(suggestions('/th'))).toEqual(['/think'])
  })

  it('puts what starts with the text ahead of what contains it', () => {
    const found = values(suggestions('/s'))
    expect(found.slice(0, 2)).toEqual(['/skills', '/settings'])
    expect(found).toContain('/tasks')
  })

  it('ignores case', () => {
    expect(values(suggestions('/TH'))).toEqual(['/think'])
  })

  it('offers nothing for a message', () => {
    expect(suggestions('hello')).toEqual([])
    expect(suggestions('')).toEqual([])
  })

  it('offers nothing for a path', () => {
    expect(suggestions('/usr/bin/python')).toEqual([])
    expect(suggestions('/usr/bin/python is broken')).toEqual([])
  })

  it('says which commands take something more', () => {
    expect(suggestions('/think')[0]).toMatchObject({ takesArgs: true, usage: '<level>' })
    expect(suggestions('/new')[0].takesArgs).toBe(false)
  })
})

describe('past the name of a command', () => {
  const argsOf = (name) => (name === '/think' ? [{ value: 'high' }, { value: 'low' }] : [])

  it('offers its choices', () => {
    expect(values(suggestions('/think ', argsOf))).toEqual(['/think high', '/think low'])
  })

  it('narrows them too', () => {
    expect(values(suggestions('/think h', argsOf))).toEqual(['/think high'])
  })

  it('offers nothing for a command with no choices', () => {
    expect(suggestions('/new chat', argsOf)).toEqual([])
  })
})

describe('what a sent line means', () => {
  it('finds a command and what came after it', () => {
    expect(parseCommand('/think high')).toEqual({ name: '/think', arg: 'high' })
    expect(parseCommand(' /NEW ')).toEqual({ name: '/new', arg: '' })
  })

  it('does not send a word that only looks like one to the model', () => {
    expect(parseCommand('/new-session')).toEqual({ unknown: '/new-session' })
    expect(parseCommand('/quit')).toEqual({ unknown: '/quit' })
  })

  it('leaves messages alone', () => {
    expect(parseCommand('hello')).toBe(null)
    expect(parseCommand('/usr/bin/python is broken')).toBe(null)
    expect(parseCommand('/etc/hosts')).toBe(null)
    expect(parseCommand('/what do you think')).toBe(null)
  })
})
