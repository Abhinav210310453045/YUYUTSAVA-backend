import { describe, expect, it } from 'vitest'
import { parsedJson, readable, readableLine } from './readable'

const noJson = (text) => expect(text).not.toMatch(/[{}[\]"]/)

describe('readable', () => {
  it('leaves plain text and numbers alone', () => {
    expect(readable('hello')).toBe('hello')
    expect(readable(3)).toBe('3')
    expect(readable(false)).toBe('false')
  })

  it('writes an object as labelled lines', () => {
    expect(readable({ path: 'a.md', max_results: 5 })).toBe('Path: a.md\nMax results: 5')
  })

  it('writes a list as bullets', () => {
    expect(readable(['one', 'two'])).toBe('• one\n• two')
  })

  it('writes nested things indented, never as JSON', () => {
    const text = readable({
      name: 'Scene',
      objects: [{ name: 'Cube', size: 2 }, 'Light'],
      options: { depth: { max: 3 } },
    })
    noJson(text)
    expect(text).toBe(
      [
        'Name: Scene',
        'Objects:',
        '  • Name: Cube',
        '    Size: 2',
        '  • Light',
        'Options:',
        '  Depth:',
        '    Max: 3',
      ].join('\n'),
    )
  })

  it('reads JSON that arrives as text', () => {
    expect(readable('{"title": "Report", "count": 2}')).toBe('Title: Report\nCount: 2')
    expect(readable({ spec: '{"x": 1}' })).toBe('Spec:\n  X: 1')
  })

  it('leaves out what is empty', () => {
    expect(readable({ a: '', b: null, c: [], d: {}, e: 'kept' })).toBe('E: kept')
    expect(readable(null)).toBe('')
    expect(readable({})).toBe('')
  })

  it('keeps a long text on its own lines', () => {
    expect(readable({ body: 'one\ntwo' })).toBe('Body:\n  one\n  two')
  })
})

describe('readableLine', () => {
  it('fits on one line', () => {
    expect(readableLine({ a: 1, b: 2 })).toBe('A: 1, B: 2')
  })
})

describe('parsedJson', () => {
  it('is null for anything else', () => {
    expect(parsedJson('plain')).toBeNull()
    expect(parsedJson('{cut off')).toBeNull()
    expect(parsedJson(3)).toBeNull()
  })
})
