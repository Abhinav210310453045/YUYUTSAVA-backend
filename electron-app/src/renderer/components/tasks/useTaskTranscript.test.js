import { describe, expect, it } from 'vitest'
import { readTranscript } from './useTaskTranscript'

const call = (tool_name, tool_args = '{}') => ({ role: 'tool_call', tool_name, tool_args })
const result = (text, status = 'success') => ({ role: 'tool_result', text, status })

describe('readTranscript', () => {
  it('shapes each tool for the block the chat draws', () => {
    const { steps } = readTranscript([call('tr_read_file', '{"path":"a"}'), result('hello')])
    expect(steps).toHaveLength(1)
    expect(steps[0].tool).toMatchObject({
      name: 'tr_read_file',
      args: { path: 'a' },
      done: true,
      out: 'hello',
      failed: false,
    })
  })

  it('leaves a running tool open, and args it cannot parse as they came', () => {
    const { steps } = readTranscript([call('tr_ls', 'not json')])
    expect(steps[0].tool).toMatchObject({ args: 'not json', done: false })
  })

  it('leaves out the agent finding its tools, and their results with them', () => {
    const { steps } = readTranscript([
      call('tool_search'),
      result('tr_read_file'),
      call('ws_search'),
      result('ok'),
    ])
    expect(steps.map((s) => s.tool.name)).toEqual(['ws_search'])
    expect(steps[0].tool.out).toBe('ok')
  })

  it('marks a step that failed', () => {
    const { steps } = readTranscript([call('tr_grep'), result('nope', 'error')])
    expect(steps[0].tool.failed).toBe(true)
  })

  it('lifts the last words out as the answer', () => {
    const { steps, answer } = readTranscript([
      { role: 'assistant', text: 'Looking now' },
      call('ws_search'),
      result('ok'),
      { role: 'assistant', text: 'All done, in full' },
    ])
    expect(answer).toBe('All done, in full')
    expect(steps.map((s) => s.text || s.tool.name)).toEqual(['Looking now', 'ws_search'])
  })

  it('keeps the latest words as a step while the task is still going', () => {
    const messages = [call('ws_search'), result('ok'), { role: 'assistant', text: 'Found two' }]
    const { steps, answer } = readTranscript(messages, true)
    expect(answer).toBe('')
    expect(steps.at(-1).text).toBe('Found two')
  })

  it('has no answer while a tool is the last thing that happened', () => {
    expect(readTranscript([call('ws_search')]).answer).toBe('')
  })
})

describe('a task that thought', () => {
  it('keeps its thinking and what it cost, in order', () => {
    const { steps } = readTranscript(
      [
        { role: 'thinking', text: 'Hm', tokens: 90, exact: true },
        { role: 'assistant', text: 'Working on it' },
      ],
      true,
    )
    expect(steps).toEqual([
      { thought: { text: 'Hm', tokens: 90, exact: true } },
      { text: 'Working on it' },
    ])
  })
})
