import { describe, expect, it } from 'vitest'
import { createRequire } from 'module'

const require = createRequire(import.meta.url)
const { fromAccount, parseFullName } = require('./userName.js')

describe('the name to greet someone by', () => {
  it('uses the first word of a full name', () => {
    expect(parseFullName('darwin', 'Abhinav Saini\n')).toBe('Abhinav')
    expect(parseFullName('win32', 'Ana\r\n')).toBe('Ana')
  })

  it('reads the full name out of a passwd line', () => {
    expect(parseFullName('linux', 'ana:x:1000:1000:Ana Silva,,,:/home/ana:/bin/bash')).toBe('Ana')
    expect(parseFullName('linux', 'ana:x:1000:1000::/home/ana:/bin/bash')).toBe('')
  })

  it('tidies an account name when that is all there is', () => {
    expect(fromAccount('abhinav0087')).toBe('Abhinav')
    expect(fromAccount('2021')).toBe('')
    expect(fromAccount('')).toBe('')
  })
})
