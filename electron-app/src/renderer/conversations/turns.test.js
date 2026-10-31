import { describe, expect, it } from 'vitest'
import { summarize, toolLabel } from './toolLabels'
import { groupTurns } from './turns'

const user = (id, text = 'hi') => ({ id, role: 'user', text })
const agent = (id, text, events = [], extra = {}) => ({
  id,
  role: 'assistant',
  text,
  events,
  ...extra,
})
const call = (name) => ({ kind: 'tool_call', name, args: {} })
const result = (name, preview) => ({ kind: 'tool_result', name, preview })

describe('groupTurns', () => {
  it('folds everything between two user messages into one turn', () => {
    const items = groupTurns([
      user('u1'),
      agent('a1', 'Looking', [call('ws_search'), result('ws_search', '12 results')]),
      agent('a2', 'Found it'),
      user('u2'),
      agent('a3', 'Sure'),
    ])
    expect(items.map((i) => i.kind)).toEqual(['row', 'turn', 'row', 'turn'])
    expect(items[1].rows.map((r) => r.message.id)).toEqual(['a1', 'a2'])
    expect(items[1].first).toBe(1)
  })

  it('pairs each result with its call', () => {
    const [turn] = groupTurns([
      agent('a1', '', [call('read_file'), result('read_file', 'one')]),
      agent('a2', '', [call('read_file'), result('read_file', 'two')]),
    ])
    expect(turn.steps.map((s) => s.result)).toEqual(['one', 'two'])
    expect(turn.steps[0].done).toBe('Read a file')
  })

  it('leaves out rows that only carried tool calls, but keeps their steps', () => {
    const [turn] = groupTurns([agent('a1', '', [call('ls')]), agent('a2', 'Done')])
    expect(turn.rows.map((r) => r.message.id)).toEqual(['a2'])
    expect(turn.steps).toHaveLength(1)
  })

  it('copies and rates the whole answer, under the id of its last message', () => {
    const [turn] = groupTurns([agent('a1', 'First'), agent('a2', 'Second')])
    expect(turn.reply.id).toBe('a2')
    expect(turn.reply.text).toBe('First\n\nSecond')
  })

  it('has no reply to act on before any text arrives', () => {
    const [turn] = groupTurns([agent('a1', '', [call('ls')], { streaming: true })])
    expect(turn.reply).toBeUndefined()
    expect(turn.hasStreaming).toBe(true)
  })

  it('keeps notices and errors in place, each ending the turn before it', () => {
    const items = groupTurns([
      agent('a1', 'One'),
      { id: 'n', role: 'notice', text: 'heads up' },
      agent('a2', 'Two'),
      agent('e', 'broke', [], { error: true }),
    ])
    expect(items.map((i) => i.kind)).toEqual(['turn', 'row', 'turn', 'row'])
    expect(items[1].index).toBe(1)
  })

  it('keeps a turn made only of an image', () => {
    const [turn] = groupTurns([agent('a1', '', [], { images: [{ visual_id: 'v' }] })])
    expect(turn.rows).toHaveLength(1)
  })

  it('shows what a helper wrote as a step of its own', () => {
    const [turn] = groupTurns([agent('a1', '', [{ kind: 'subagent_text', text: 'working' }])])
    expect(turn.steps[0]).toMatchObject({ done: 'A helper wrote', text: 'working' })
  })
})

describe('toolLabel', () => {
  it('speaks plainly about the tools it knows', () => {
    expect(toolLabel('start_async_task').done).toBe('Started a background task')
    expect(toolLabel('ws_tavily_search').live).toBe('Searching the web')
    expect(toolLabel('mem_save').done).toBe('Checked its memory')
  })

  it('makes do with any other name', () => {
    expect(toolLabel('send_email').done).toBe('Used send email')
    expect(toolLabel().done).toBe('Used ')
  })
})

describe('summarize', () => {
  it('reads as a sentence', () => {
    expect(summarize(['Searched the web'])).toBe('Searched the web')
    expect(summarize(['Searched the web', 'Read a file'])).toBe('Searched the web and read a file')
    expect(summarize(['A', 'B', 'C'])).toBe('A, b and c')
  })

  it('counts repeats rather than listing them', () => {
    expect(summarize(['Read a file', 'Read a file'])).toBe('Read a file ×2')
  })

  it('stops at three kinds', () => {
    expect(summarize(['A', 'B', 'C', 'D', 'E'])).toBe('A, b, c and 2 more')
  })

  it('has nothing to say about no steps', () => {
    expect(summarize([])).toBe('')
  })
})
