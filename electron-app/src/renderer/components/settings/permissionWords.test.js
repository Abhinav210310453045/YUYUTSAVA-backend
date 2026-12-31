import { describe, expect, it } from 'vitest'
import { fileTitle, folderLabel, inOrder, levelNamed, ruleLabel } from './permissionWords'

const file = (scope, about = '') => ({ scope, about })

describe('the permissions page', () => {
  it('names where a permission counts', () => {
    expect(fileTitle(file('everywhere'), '/w')).toBe('Everywhere')
    expect(fileTitle(file('project', '/w'), '/w')).toBe('This project')
    expect(fileTitle(file('project', '/a/shop'), '/w')).toBe('shop')
    expect(fileTitle(file('project', 'C:\\a\\shop'), '/w')).toBe('shop')
    expect(fileTitle(file('chat', 'x'), '/w')).toBe('One chat')
  })

  it('says it in the words the question used', () => {
    expect(ruleLabel({ decision: 'allow', says: 'read files in ~/x' })).toBe('Read files in ~/x')
    expect(ruleLabel({ decision: 'deny', says: 'read ~/x' })).toBe('Never read ~/x')
    expect(folderLabel({ path: '/d', change: true })).toBe('Read and change files in /d')
  })

  it('puts this project first', () => {
    const files = [file('chat'), file('project', '/a'), file('everywhere'), file('project', '/w')]
    expect(inOrder(files, '/w').map((f) => f.about || f.scope)).toEqual([
      '/w',
      'everywhere',
      '/a',
      'chat',
    ])
  })

  it('falls back to the standard level', () => {
    expect(levelNamed('nonsense').value).toBe('standard')
  })
})
