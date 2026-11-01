import { describe, expect, it } from 'vitest'
import { foldRun, groupTurns, isBetweenSteps, voiceRows } from './turns'

const user = (id, text = 'hi') => ({ id, role: 'user', text })
const agent = (id, text, events = [], extra = {}) => ({
  id,
  role: 'assistant',
  text,
  events,
  ...extra,
})
const call = (name, id) => ({ kind: 'tool_call', id, name, args: {} })
const result = (name, preview, id) => ({ kind: 'tool_result', id, name, preview })
const toolsOf = (turn) => turn.blocks.filter((b) => b.kind === 'run').flatMap((b) => b.tools)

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

  it('keeps words and tools in the order they happened', () => {
    const [turn] = groupTurns([
      agent('a1', 'First I look', [call('tr_ls', 'c1'), result('tr_ls', 'x', 'c1')]),
      agent('a2', 'Then I run', [call('tr_execute', 'c2')]),
      agent('a3', 'Done'),
    ])
    expect(turn.blocks.map((b) => (b.kind === 'run' ? b.tools[0].name : b.message.text))).toEqual([
      'First I look',
      'tr_ls',
      'Then I run',
      'tr_execute',
      'Done',
    ])
  })

  it('gives parallel calls their own results, whatever order those land in', () => {
    const landing = (...results) =>
      groupTurns([
        agent('a1', '', [call('tr_read_file', 'a'), call('tr_read_file', 'b'), ...results]),
      ])
    const first = result('tr_read_file', 'first', 'a')
    const second = result('tr_read_file', 'second', 'b')
    expect(toolsOf(landing(first, second)[0]).map((t) => t.out)).toEqual(['first', 'second'])
    expect(toolsOf(landing(second, first)[0]).map((t) => t.out)).toEqual(['first', 'second'])
  })

  it('pairs by name when an older daemon sends no ids', () => {
    const [turn] = groupTurns([
      agent('a1', '', [call('read_file'), result('read_file', 'one')]),
      agent('a2', '', [call('read_file'), result('read_file', 'two')]),
    ])
    expect(toolsOf(turn).map((t) => t.out)).toEqual(['one', 'two'])
  })

  it('takes the whole output when there is one, and carries a failure', () => {
    const [turn] = groupTurns([
      agent('a1', '', [
        call('tr_ls', 'c'),
        { kind: 'tool_result', id: 'c', preview: 'short', full: 'the whole', error: true },
      ]),
    ])
    expect(toolsOf(turn)[0]).toMatchObject({ out: 'the whole', failed: true, done: true })
  })

  it('leaves the agent finding its tools off screen, and pairs around it', () => {
    const [turn] = groupTurns([
      agent('a1', '', [
        call('tool_search', 's'),
        call('tr_ls', 'l'),
        result('tool_search', 'found', 's'),
        result('tr_ls', 'listed', 'l'),
      ]),
    ])
    expect(toolsOf(turn).map((t) => [t.name, t.out])).toEqual([['tr_ls', 'listed']])
  })

  it('leaves out rows that only carried tool calls, but keeps their steps', () => {
    const [turn] = groupTurns([agent('a1', '', [call('ls')]), agent('a2', 'Done')])
    expect(turn.rows.map((r) => r.message.id)).toEqual(['a2'])
    expect(toolsOf(turn)).toHaveLength(1)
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

  it("puts a helper's words in the block of the helper that wrote them", () => {
    const [turn] = groupTurns([
      agent('a1', '', [
        call('task', 't'),
        { kind: 'subagent_text', text: 'working ' },
        { kind: 'subagent_text', text: 'hard' },
      ]),
    ])
    expect(toolsOf(turn)[0].words).toBe('working hard')
  })

  it('still shows a helper with no block to sit in', () => {
    const [turn] = groupTurns([agent('a1', '', [{ kind: 'subagent_text', text: 'working' }])])
    expect(turn.blocks[0]).toMatchObject({ kind: 'note', text: 'working' })
  })

  it('shows a log line where it happened', () => {
    const [turn] = groupTurns([agent('a1', 'Hi', [{ kind: 'log', text: 'preparing' }])])
    expect(turn.blocks.map((b) => b.kind)).toEqual(['text', 'note'])
  })
})

describe('foldRun', () => {
  const tools = (n) => Array.from({ length: n }, (_, i) => i)

  it('shows a short run whole', () => {
    expect(foldRun(tools(5))).toEqual({ earlier: [], recent: tools(5) })
  })

  it('keeps the latest of a long run on show', () => {
    const { earlier, recent } = foldRun(tools(12))
    expect(earlier).toEqual(tools(7))
    expect(recent).toEqual([7, 8, 9, 10, 11])
  })
})

describe('voiceRows', () => {
  it('keeps the bubbles and puts the tools between them', () => {
    const messages = [
      user('u'),
      agent('a1', 'Looking', [call('tr_ls', 'c')]),
      agent('a2', 'Found it'),
      { id: 'n', role: 'notice', text: 'heads up' },
    ]
    const rows = voiceRows(messages)
    expect(rows.map((r) => r.message?.id || r.tools[0].name)).toEqual([
      'u',
      'a1',
      'tr_ls',
      'a2',
      'n',
    ])
    expect(rows.find((r) => r.message?.id === 'a2').index).toBe(2)
    expect(rows.at(-1).index).toBe(3)
  })
})

describe('isBetweenSteps', () => {
  const turnOf = (...events) => groupTurns([agent('a', '', events)])[0]

  it('is true with no blocks yet, and once every tool has answered', () => {
    expect(isBetweenSteps(groupTurns([agent('a', '')])[0])).toBe(true)
    expect(isBetweenSteps(turnOf(call('tr_ls', 'c'), result('tr_ls', 'x', 'c')))).toBe(true)
  })

  it('is false while a tool runs or words are streaming', () => {
    expect(isBetweenSteps(turnOf(call('tr_ls', 'c')))).toBe(false)
    expect(isBetweenSteps(groupTurns([agent('a', 'Hi', [], { streaming: true })])[0])).toBe(false)
  })
})

describe('thinking in a turn', () => {
  const assistant = (id, text, events) => ({ id, role: 'assistant', text, events })
  const blocks = (messages) => groupTurns(messages)[0].blocks

  it('comes before the words of its message, though its summary arrives after', () => {
    const thought = { kind: 'thinking', text: 'Hm', tokens: 10, open: false }
    expect(blocks([assistant('a', 'Hello', [thought])]).map((b) => b.kind)).toEqual([
      'thinking',
      'text',
    ])
  })

  it('comes before the tools of its message', () => {
    const thought = { kind: 'thinking', text: 'Hm', open: false }
    const call = { kind: 'tool_call', id: '1', name: 'tr_read_file', args: {} }
    expect(blocks([assistant('a', '', [call, thought])]).map((b) => b.kind)).toEqual([
      'thinking',
      'run',
    ])
  })

  it('stops being live once the words start', () => {
    const thought = { kind: 'thinking', text: 'Hm', open: true }
    expect(blocks([assistant('a', '', [thought])])[0].open).toBe(true)
    expect(blocks([assistant('a', 'Hello', [thought])])[0].open).toBe(false)
  })

  it('keeps a turn of only thoughts on screen', () => {
    const thought = { kind: 'thinking', text: 'Hm', open: false }
    expect(blocks([assistant('a', '', [thought])])).toHaveLength(1)
  })

  it('needs no Working line while it says so itself', () => {
    const open = { kind: 'thinking', text: 'Hm', open: true }
    const [turn] = groupTurns([assistant('a', '', [open])])
    expect(isBetweenSteps(turn)).toBe(false)
  })

  it('leaves the Working line to say the turn goes on once it has closed', () => {
    const closed = { kind: 'thinking', text: 'Hm', open: false }
    const [turn] = groupTurns([assistant('a', '', [closed])])
    expect(isBetweenSteps(turn)).toBe(true)
  })

  it('stays off the voice screen', () => {
    const thought = { kind: 'thinking', text: 'Hm', open: false }
    expect(voiceRows([assistant('a', 'Hello', [thought])])).toHaveLength(1)
  })
})

describe('the steps of a turn', () => {
  const call = (id, status) => ({
    kind: 'tool_call',
    id,
    name: 'write_todos',
    args: { todos: [{ content: 'Read', status }] },
  })
  const read = (id) => ({ kind: 'tool_call', id, name: 'tr_read_file', args: {} })
  const assistant = (id, events) => ({ id, role: 'assistant', text: '', events })
  const tools = (messages) =>
    groupTurns(messages)[0]
      .blocks.filter((b) => b.kind === 'run')
      .flatMap((b) => b.tools)

  it('is one list, however often the agent rewrites it', () => {
    const found = tools([
      assistant('a', [call('1', 'in_progress')]),
      assistant('b', [read('2')]),
      assistant('c', [call('3', 'completed')]),
    ])
    expect(found.filter((t) => t.name === 'write_todos')).toHaveLength(1)
  })

  it('shows the latest state, where it first appeared', () => {
    const [first] = tools([
      assistant('a', [call('1', 'in_progress')]),
      assistant('b', [read('2')]),
      assistant('c', [call('3', 'completed')]),
    ])
    expect(first.args.todos[0].status).toBe('completed')
  })

  it('still pairs each result with its own call', () => {
    const [first] = tools([
      assistant('a', [
        call('1', 'in_progress'),
        { kind: 'tool_result', id: '1', name: 'write_todos', preview: 'ok' },
      ]),
    ])
    expect(first.done).toBe(true)
  })

  it('stays on show however long the run gets', () => {
    const run = [
      { key: 's', name: 'write_todos' },
      ...Array.from({ length: 9 }, (_, i) => ({ key: i, name: 'tr_read_file' })),
    ]
    const { earlier, recent } = foldRun(run)
    expect(recent[0].name).toBe('write_todos')
    expect(recent).toHaveLength(6)
    expect(earlier).toHaveLength(4)
  })
})
