import { describe, expect, it } from 'vitest'
import { readTranscript } from './useTaskTranscript'

const call = (tool_name, tool_args = '{}') => ({ role: 'tool_call', tool_name, tool_args })
const result = (text, status = 'success') => ({ role: 'tool_result', text, status })

describe('readTranscript', () => {
  it('turns tools into plain steps and keeps their detail', () => {
    const { steps } = readTranscript([call('tr_read_file', '{"path":"a"}'), result('hello')])
    expect(steps).toHaveLength(1)
    expect(steps[0].label).toBe('Read a file')
    expect(steps[0].detail).toContain('"path": "a"')
    expect(steps[0].detail).toContain('hello')
  })

  it('leaves out the agent finding its tools, and their results with them', () => {
    const { steps } = readTranscript([
      call('tool_search'),
      result('tr_read_file'),
      call('ws_search'),
      result('ok'),
    ])
    expect(steps.map((s) => s.label)).toEqual(['Searched the web'])
    expect(steps[0].detail).not.toContain('tr_read_file')
  })

  it('marks a step that failed', () => {
    const { steps } = readTranscript([call('tr_grep'), result('nope', 'error')])
    expect(steps[0].failed).toBe(true)
  })

  it('lifts the last words out as the answer', () => {
    const { steps, answer } = readTranscript([
      { role: 'assistant', text: 'Looking now' },
      call('ws_search'),
      result('ok'),
      { role: 'assistant', text: 'All done, in full' },
    ])
    expect(answer).toBe('All done, in full')
    expect(steps.map((s) => s.label)).toEqual(['Wrote', 'Searched the web'])
  })

  it('has no answer while a tool is the last thing that happened', () => {
    expect(readTranscript([call('ws_search')]).answer).toBe('')
  })
})
