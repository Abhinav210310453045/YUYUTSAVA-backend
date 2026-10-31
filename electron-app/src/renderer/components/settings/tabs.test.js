import { describe, expect, it } from 'vitest'
import {
  changedKeys,
  isOn,
  optionWords,
  sectionsFor,
  tabNamed,
  tabOfGroup,
  unsavedLabel,
} from './tabs'

const v = (key) => ({ key })
const GROUPS = [
  { name: 'Daemon', vars: [v('PORT'), v('YUYUTSAVA_ASYNC_SUBAGENTS')] },
  { name: 'Voice', vars: [v('STT'), v('WAKE_WORDS'), v('WAKE_THRESHOLD')] },
  { name: 'Search', vars: [v('TAVILY')] },
]

describe('Settings layout', () => {
  it('puts a group nobody has placed on System', () => {
    expect(tabOfGroup('Something added next year')).toBe('system')
    expect(sectionsFor('system', [{ name: 'Quotas', vars: [v('Q')] }])).toEqual([
      { title: 'Quotas', vars: [v('Q')], more: [] },
    ])
  })

  it('places every group the catalog has today', () => {
    expect(tabOfGroup('Notifications')).toBe('general')
    expect(tabOfGroup('Model Routing')).toBe('models')
    expect(tabOfGroup('Voice')).toBe('voice')
    expect(tabOfGroup('Search')).toBe('agents')
    expect(tabOfGroup('Diagrams')).toBe('agents')
    expect(tabOfGroup('Memory & Embeddings')).toBe('memory')
    expect(tabOfGroup('Context')).toBe('memory')
    for (const name of ['Daemon', 'Execution & Docker', 'Storage', 'Resources', 'Observability']) {
      expect(tabOfGroup(name)).toBe('system')
    }
  })

  it('moves carved fields to their own tab, and only shows them once', () => {
    const agents = sectionsFor('agents', GROUPS)
    expect(agents[0]).toMatchObject({ title: 'Background tasks', carved: true })
    expect(agents[0].vars.map((x) => x.key)).toEqual(['YUYUTSAVA_ASYNC_SUBAGENTS'])
    expect(agents[0].vars[0].label).toBe('Run tasks in the background')
    const system = sectionsFor('system', GROUPS)
    expect(system.flatMap((s) => s.vars)).toEqual([v('PORT')])
  })

  it('splits wake words from speech, with fine tuning behind a popup', () => {
    expect(
      sectionsFor('voice', GROUPS).map((s) => [s.title, s.vars.length, s.more.length]),
    ).toEqual([
      ['Wake words', 1, 1],
      ['Speech', 1, 0],
    ])
  })

  it('keeps a section that is nothing but fine tuning', () => {
    const groups = [{ name: 'Context', vars: [v('YUYUTSAVA_CONTEXT_KEEP_MESSAGES')] }]
    expect(sectionsFor('memory', groups)).toMatchObject([{ title: 'Long chats', vars: [] }])
  })

  it('lists groups in the order the tab gives, not the catalog', () => {
    const groups = [
      { name: 'Context', vars: [v('A')] },
      { name: 'Memory & Embeddings', vars: [v('B')] },
    ]
    expect(sectionsFor('memory', groups).map((s) => s.title)).toEqual(['Memory', 'Long chats'])
  })

  it('names choices in words, and leaves ones it does not know', () => {
    expect(optionWords('faster_whisper')).toBe('Faster Whisper, on this computer')
    expect(optionWords('something')).toBe('something')
  })

  it('drops a group left with nothing to show', () => {
    const groups = [{ name: 'Voice', vars: [v('WAKE_WORDS')] }]
    expect(sectionsFor('voice', groups).map((s) => s.title)).toEqual(['Wake words'])
  })

  it('falls back to the first tab for a link to one that is gone', () => {
    expect(tabNamed('nothing').value).toBe('general')
    expect(tabNamed('usage').value).toBe('usage')
  })
})

describe('isOn', () => {
  it('reads every spelling the backend accepts', () => {
    for (const value of ['1', 'true', 'TRUE', 'yes', 'on', ' 1 ']) {
      expect(isOn(value)).toBe(true)
    }
    for (const value of ['0', 'false', 'no', 'off']) expect(isOn(value)).toBe(false)
  })

  it('uses the default until something is stored', () => {
    expect(isOn('', '1')).toBe(true)
    expect(isOn(undefined, 'on')).toBe(true)
    expect(isOn(undefined, '0')).toBe(false)
    expect(isOn('0', '1')).toBe(false)
  })
})

describe('unsaved changes', () => {
  it('finds what differs, treating unset as empty', () => {
    expect(changedKeys({ a: '1', b: '2', c: '' }, { a: '1', b: '3' })).toEqual(['b'])
    expect(changedKeys({ a: '1' }, {})).toEqual(['a'])
  })

  it('says so in words', () => {
    expect(unsavedLabel(1, false)).toBe('1 unsaved change')
    expect(unsavedLabel(3, true)).toBe('3 unsaved changes, needs a restart')
  })
})
