import { describe, expect, it } from 'vitest'
import { createRequire } from 'module'

const require = createRequire(import.meta.url)
const { DEFAULT, parseTheme } = require('./theme.js')

describe('parseTheme', () => {
  it('reads a saved pair', () => {
    const pair = { id: 'day', ground: '#ffffff', ink: '#000000' }
    expect(parseTheme(JSON.stringify(pair))).toEqual(pair)
  })

  it('opens on the default rather than a broken colour', () => {
    expect(parseTheme('not json')).toBe(DEFAULT)
    expect(parseTheme('{"ground":"red","ink":"#000000"}')).toBe(DEFAULT)
    expect(parseTheme('null')).toBe(DEFAULT)
  })
})
