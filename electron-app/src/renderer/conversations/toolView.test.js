import { describe, expect, it } from 'vitest'
import {
  hasWord,
  isHousekeeping,
  isMcp,
  taskIdIn,
  toolFailed,
  toolInput,
  toolOutcome,
  toolOutput,
  toolTarget,
  toolWord,
} from './toolView'

const envelope = (result) => JSON.stringify({ status: 'success', result })

describe('toolWord', () => {
  it('gives the owner’s words to YUYUTSAVA’s own tools', () => {
    const words = {
      tr_read_file: 'READ',
      tr_write_file: 'WRITE',
      edit_file: 'EDIT',
      tr_delete_file: 'DELETE',
      tr_ls: 'LIST',
      tr_grep: 'SEARCH',
      tr_glob: 'SEARCH',
      tr_execute: 'RUN',
      tr_run_python: 'RUN',
      ws_tavily_search: 'WEBSEARCH',
      ws_exa_search: 'WEBSEARCH',
      tr_fetch_url: 'WEBFETCH',
      ws_exa_get_contents: 'WEBFETCH',
      tr_ask_user: 'ASK',
      tr_request_access: 'ASK',
      write_todos: 'STEPS',
      task: 'AGENT',
      start_async_task: 'BACKGROUND',
      list_async_tasks: 'BACKGROUND',
      todo_get: 'TODO',
      mem_save: 'MEMORY',
      um_note: 'MEMORY',
      ctx_history: 'RECALL',
      sk_search_skill: 'SKILL',
      vis_chart: 'VISUAL',
      artifact_create: 'ARTIFACT',
      db_list: 'DATABASE',
      tr_sysinfo: 'SYSTEM',
    }
    for (const [name, word] of Object.entries(words)) expect(toolWord(name)).toBe(word)
  })

  it('leaves an MCP tool’s name exactly as it came', () => {
    const name = 'blender-mcp__execute_blender_code'
    expect(isMcp(name)).toBe(true)
    expect(toolWord(name)).toBe(name)
    expect(hasWord(name)).toBe(false)
  })

  it('never takes a word from a prefix for an MCP tool', () => {
    // A server whose name starts like a family of ours must not read as one.
    expect(toolWord('db_main__query')).toBe('db_main__query')
    expect(toolWord('todo_app__list')).toBe('todo_app__list')
    expect(toolTarget('db_main__query', { query: 'x', title: 'y' })).toBe('x')
  })

  it('follows the backend’s rule for what counts as MCP', () => {
    expect(isMcp('__tool')).toBe(false)
    expect(isMcp('server__')).toBe(false)
    expect(isMcp('tr_read_file')).toBe(false)
  })

  it('keeps any other tool’s own name, so nothing goes unlabelled', () => {
    expect(toolWord('send_email')).toBe('send_email')
    expect(hasWord('send_email')).toBe(false)
    expect(toolWord()).toBe('')
  })
})

describe('taskIdIn', () => {
  it('reads the task a start_async_task result names', () => {
    expect(taskIdIn('Launched async subagent. task_id: 01a2-b3')).toBe('01a2-b3')
    expect(taskIdIn('nothing here')).toBeNull()
    expect(taskIdIn(undefined)).toBeNull()
  })
})

describe('isHousekeeping', () => {
  it('is only the agent finding its own tools', () => {
    expect(isHousekeeping('tool_search')).toBe(true)
    expect(isHousekeeping('tr_ls')).toBe(false)
  })
})

describe('toolTarget', () => {
  it('names the one argument that matters', () => {
    expect(toolTarget('tr_read_file', { path: 'a.md', reason: 'why' })).toBe('a.md')
    expect(toolTarget('tr_execute', { command: 'pytest  -q\n', reason: 'why' })).toBe('pytest -q')
    expect(toolTarget('ws_tavily_search', { query: 'gpu', max_results: 5 })).toBe('gpu')
    expect(toolTarget('tr_run_python', { script_path: 'tidy.py', reason: 'x' })).toBe('tidy.py')
    expect(toolTarget('db_query', { db: 'main', sql: 'select 1' })).toBe('select 1')
  })

  it('says where a search looked, unless that is everywhere', () => {
    expect(toolTarget('tr_grep', { pattern: 'x', path: 'src' })).toBe('x in src')
    expect(toolTarget('tr_grep', { pattern: 'x', path: '.' })).toBe('x')
  })

  it('keeps the end of a long path, where its name is', () => {
    expect(toolTarget('tr_read_file', { path: '/a/b/c/d/notes/plan.md' })).toBe('…/d/notes/plan.md')
    expect(toolTarget('tr_read_file', { path: 'notes/plan.md' })).toBe('notes/plan.md')
    const kept = '/home/me/blobs/attachments/0f7a4e8f/original-my clip.mp4'
    expect(toolTarget('tr_view_file', { path: kept })).toBe('my clip.mp4')
    expect(toolTarget('tr_read_file', { path: 'C:\\x\\y\\z\\plan.md' })).toBe('…/y/z/plan.md')
    expect(toolTarget('tr_glob', { pattern: '*.md', path: '/a/b/c/d' })).toBe('*.md in …/b/c/d')
  })

  it('counts a plan, and shortens a list of pages', () => {
    expect(toolTarget('write_todos', { todos: [{}, {}, {}] })).toBe('3 steps')
    expect(toolTarget('ws_exa_get_contents', { urls: ['a', 'b', 'c'] })).toBe('a +2 more')
  })

  it('shows what was asked, however it was written', () => {
    expect(toolTarget('tr_ask_user', { question: 'Which?' })).toBe('Which?')
    expect(toolTarget('tr_ask_user', { questions: [{ question: 'Which?' }] })).toBe('Which?')
    expect(toolTarget('tr_ask_user', { questions: [{}, {}] })).toBe('2 questions')
  })

  it('finds something for a tool it has no entry for', () => {
    expect(toolTarget('x__y', { user_prompt: 'make a cube' })).toBe('make a cube')
    expect(toolTarget('x__y', { weird: 'value' })).toBe('value')
    expect(toolTarget('tr_sysinfo', { reason: 'Checking the machine' })).toBe(
      'Checking the machine',
    )
    expect(toolTarget('x__y', { n: 3 })).toBe('')
  })

  it('copes with no args or plain text args', () => {
    expect(toolTarget('tr_ls')).toBe('')
    expect(toolTarget('tr_ls', 'raw text')).toBe('raw text')
  })
})

describe('toolOutcome', () => {
  it('reads the real tool envelopes', () => {
    const read = envelope({ content: 'a\nb', total_lines: 120, returned_lines: 2 })
    expect(toolOutcome('tr_read_file', read)).toBe('120 lines')
    expect(toolOutcome('tr_read_file', envelope({ total_lines: 1 }))).toBe('1 line')
    expect(toolOutcome('tr_ls', envelope({ entries: [], total: 14 }))).toBe('14 entries')
    expect(toolOutcome('tr_ls', envelope({ entries: [], total: 1 }))).toBe('1 entry')
    expect(toolOutcome('tr_glob', envelope({ entries: [], total: 3 }))).toBe('3 files')
    expect(toolOutcome('tr_write_file', envelope({ written_to: 'a' }))).toBe('Saved')
    expect(toolOutcome('tr_delete_file', envelope({ deleted: 'a' }))).toBe('Deleted')
  })

  it('reads a command’s output', () => {
    const run = (result) => envelope({ exit_code: 0, stderr: '', stdout: '', ...result })
    expect(toolOutcome('tr_execute', run({ stdout: 'one\ntwo\nthree' }))).toBe('one +2 lines')
    expect(toolOutcome('tr_execute', run({}))).toBe('Done')
    expect(toolOutcome('tr_execute', run({ exit_code: 2 }))).toBe('Did not work')
    expect(toolOutcome('tr_grep', run({ stdout: 'a\nb' }))).toBe('2 matches')
    expect(toolOutcome('tr_grep', run({ exit_code: 1 }))).toBe('No matches')
  })

  it('says how a command in the background stands', () => {
    const started = envelope({ kind: 'background', number: 2, says: 'Command 2 runs.' })
    expect(toolOutcome('tr_execute', started)).toBe('Runs in the background')
    const state = (word) => JSON.stringify({ status: 'success', state: word, output: 'x' })
    expect(toolOutcome('tr_command_output', state('running'))).toBe('Running')
    expect(toolOutcome('tr_command_stop', state('stopped'))).toBe('Stopped')
    expect(toolOutcome('tr_command_output', state('ended'))).toBe('Ended')
  })

  it('reads web results, and the answer to a question', () => {
    expect(toolOutcome('ws_tavily_search', '{"result_count": 8, "results": []}')).toBe('8 results')
    expect(toolOutcome('tr_ask_user', envelope({ response: 'Postgres' }))).toBe('Postgres')
  })

  it('says what a pushed-aside output was', () => {
    expect(toolOutcome('tr_glob', '{"offloaded": true, "size_chars": 72784}')).toBe(
      '73k characters',
    )
  })

  it('has its own words for tools that only report back', () => {
    expect(toolOutcome('cancel_async_task', '{}')).toBe('Stopped')
    expect(toolOutcome('start_async_task', 'task_id=abc')).toBe('Started')
  })

  it('takes the first line of plain text, cut short', () => {
    expect(toolOutcome('ctx_recall', '\nfirst line\nsecond')).toBe('first line')
    expect(toolOutcome('x__y', 'z'.repeat(80))).toHaveLength(48)
  })

  it('never shows raw JSON, even when it arrived cut off', () => {
    expect(toolOutcome('tr_read_file', '{"request_id": "abc", "res')).toBe('Done')
    expect(toolOutcome('x__y', '{"name": "Scene"}')).toBe('Done')
    expect(toolOutcome('x__y', '')).toBe('Done')
  })

  it('counts a bad exit as a failure, but not grep finding nothing', () => {
    const exit = (exit_code) => envelope({ exit_code, stdout: '', stderr: '' })
    expect(toolFailed('tr_execute', exit(1))).toBe(true)
    expect(toolFailed('tr_execute', exit(0))).toBe(false)
    expect(toolFailed('tr_grep', exit(1))).toBe(false)
    expect(toolFailed('tr_grep', exit(2))).toBe(true)
    expect(toolFailed('tr_ls', 'plain text')).toBe(false)
    expect(toolFailed('tr_ls', 'plain text', true)).toBe(true)
  })

  it('says a failure plainly, whatever the body', () => {
    expect(toolOutcome('tr_read_file', envelope({ total_lines: 3 }), true)).toBe('Did not work')
  })
})

describe('toolInput', () => {
  it('leaves the reason for its own line', () => {
    expect(toolInput('tr_execute', { command: 'ls -la', reason: 'look' })).toBe('ls -la')
  })

  it('labels each argument when there are several', () => {
    expect(toolInput('tr_read_file', { path: 'a', limit: 5, reason: 'r' })).toBe(
      'Path: a\nLimit: 5',
    )
  })

  it('copes with nothing, and with text', () => {
    expect(toolInput('tr_ls')).toBe('')
    expect(toolInput('tr_ls', { reason: 'only' })).toBe('')
    expect(toolInput('tr_ls', 'raw')).toBe('raw')
  })

  it('writes a question out as the question it was', () => {
    const questions = [
      {
        question: 'Which colour pair?',
        options: [{ label: 'Night', description: 'White on black' }, { label: 'Paper' }],
      },
      { question: 'Which size?' },
    ]
    expect(toolInput('tr_ask_user', { questions })).toBe(
      'Which colour pair?\n• Night: White on black\n• Paper\n\nWhich size?',
    )
    expect(toolInput('tr_ask_user', { question: 'Sure?', options: ['Yes'] })).toBe('Sure?\n• Yes')
  })

  it('writes a plan as a list', () => {
    const todos = [
      { content: 'Read', status: 'completed' },
      { content: 'Write', status: 'in_progress' },
      { content: 'Check', status: 'pending' },
    ]
    expect(toolInput('write_todos', { todos })).toBe('✓ Read\n→ Write\n• Check')
  })

  it('never shows JSON for a tool it knows nothing about', () => {
    const text = toolInput('x__y', { spec: { kind: 'bar', series: [1, 2] }, title: 'T' })
    expect(text).not.toMatch(/[{}"]/)
    expect(text).toContain('Series:')
  })
})

describe('toolOutput', () => {
  it('shows a file as text and a folder as a list', () => {
    expect(toolOutput(envelope({ content: 'hello\nworld' }))).toBe('hello\nworld')
    const entries = [
      { name: 'src', type: 'dir' },
      { name: 'a.md', type: 'file' },
    ]
    expect(toolOutput(envelope({ entries }))).toBe('src/\na.md')
  })

  it('shows a command’s output, its errors and a bad exit', () => {
    const body = envelope({ exit_code: 3, stdout: 'out', stderr: 'err' })
    expect(toolOutput(body)).toBe('out\n\nerr\n\nExit code 3')
  })

  it('shows web results as things to read', () => {
    const body = JSON.stringify({ results: [{ title: 'T', url: 'u', snippet: 's', i: 1 }] })
    expect(toolOutput(body)).toBe('T\nu\ns')
  })

  it('shows what went wrong rather than the envelope', () => {
    const body = JSON.stringify({ status: 'error', error: { message: 'No such file' } })
    expect(toolOutput(body)).toBe('No such file')
    expect(toolOutput('{"status": "denied", "error": "Not allowed"}')).toBe('Not allowed')
  })

  it('shows both ends of a pushed-aside output and says so', () => {
    const body = JSON.stringify({ offloaded: true, size_chars: 900, head: 'start', tail: 'end' })
    expect(toolOutput(body)).toBe(
      'start\n…\nend\n…\n900 characters in all. The agent can read the rest.',
    )
  })

  it('leaves out the ends of a pushed-aside output when they are cut JSON', () => {
    const head = '{"request_id":"8e40","status":"succ'
    const body = JSON.stringify({ offloaded: true, size_chars: 900, head, tail: '"}]}' })
    expect(toolOutput(body)).toBe('900 characters in all. The agent can read the rest.')
  })

  it('drops the tool’s bookkeeping', () => {
    const body = JSON.stringify({ status: 'ok', artifact_id: 'a1', kind: 'x', title: 'Report' })
    expect(toolOutput(body)).toBe('Title: Report')
    expect(toolOutput('{"status": "ok"}')).toBe('Done')
  })

  it('never shows JSON, whatever comes back', () => {
    const scene = JSON.stringify({ name: 'Scene', objects: [{ name: 'Cube' }] })
    expect(toolOutput(scene)).not.toMatch(/[{}"]/)
    expect(toolOutput('[{"a": 1}]')).not.toMatch(/[{}"]/)
    expect(toolOutput('{"request_id": "abc", "res')).toBe(
      'The full output is too long to show here.',
    )
    const rest = envelope({ written_to: '/a/b', bytes: 3 })
    expect(toolOutput(rest)).toBe('Written to: /a/b\nBytes: 3')
  })

  it('falls back to labelled lines, or the text as it came', () => {
    expect(toolOutput('{"a": 1}')).toBe('A: 1')
    expect(toolOutput('plain')).toBe('plain')
    expect(toolOutput(undefined)).toBe('')
  })
})
