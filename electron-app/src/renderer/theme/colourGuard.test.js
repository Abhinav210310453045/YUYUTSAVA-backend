import { createRequire } from 'module'
import { describe, expect, it } from 'vitest'

const require = createRequire(import.meta.url)
const { countLiterals } = require('../../../scripts/check-colour-literals.js')

describe('countLiterals', () => {
  it('counts a colour written directly', () => {
    expect(countLiterals("border: '1px solid rgba(120,160,255,.1)'")).toBe(1)
    expect(countLiterals('color: #abc;')).toBe(1)
    expect(countLiterals("background: '#00ff88'")).toBe(1)
    expect(countLiterals("color:'red'")).toBe(1)
    expect(countLiterals('background: white;')).toBe(1)
    expect(countLiterals('hsl(120, 50%, 50%)')).toBe(1)
  })

  it('leaves tokens alone', () => {
    expect(countLiterals("color: 'var(--ink)'")).toBe(0)
    expect(countLiterals("background: 'rgba(var(--ink-rgb), 0.1)'")).toBe(0)
    expect(countLiterals('`color-mix(in srgb, ${color} 12%, transparent)`')).toBe(0)
  })

  it('is not fooled by things that only look like colours', () => {
    expect(countLiterals("document.getElementById('#root')")).toBe(0)
    expect(countLiterals("href='#settings'")).toBe(0)
    expect(countLiterals('&#128077;')).toBe(0)
    expect(countLiterals('color: BLUE,')).toBe(0)
    expect(countLiterals("fetch('http://127.0.0.1:7654/#abc')")).toBe(0)
  })

  it('ignores comments', () => {
    expect(countLiterals('// used to be #00ff88')).toBe(0)
    expect(countLiterals('/* rgba(1,2,3,.5) */')).toBe(0)
    expect(countLiterals('{/* #123456 */}')).toBe(0)
  })

  it('honours a stated reason, on that line only', () => {
    const source = "background: '#fff', // colour-ok: diagrams assume white\ncolor: '#000'"
    expect(countLiterals(source)).toBe(1)
  })
})
