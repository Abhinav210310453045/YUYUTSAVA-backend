import WORDS from './toolWords.json'

// How a tool call reads on screen: a word, what it acted on, how it went, and the
// full input and output behind a click. Only YUYUTSAVA's own tools have a word
// (toolWords.json, checked against the real tools by test_tool_words.py). An MCP
// tool, and any tool the table doesn't know, keeps its own name.

// `<server>__<tool>`, the rule in yuyutsava/mcp/naming.py.
const MCP_SEPARATOR = '__'
const OUTCOME_CHARS = 48

export function isMcp(name = '') {
  const at = name.indexOf(MCP_SEPARATOR)
  return at > 0 && at + MCP_SEPARATOR.length < name.length
}

// The agent finding its own tools is its own business, not a step of the work.
export const isHousekeeping = (name) => name === 'tool_search'

function entry(name) {
  if (isMcp(name)) return null
  const exact = WORDS.exact[name]
  if (exact) return exact
  return WORDS.prefix.find(([prefix]) => name.startsWith(prefix))?.slice(1) || null
}

// An uppercase word, or the name exactly as the tool gave it.
export const toolWord = (name = '') => entry(name)?.[0] || name
export const hasWord = (name = '') => !!entry(name)

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
const oneLine = (value) => String(value).replace(/\s+/g, ' ').trim()
const clip = (text, chars) => (text.length > chars ? `${text.slice(0, chars - 1)}…` : text)

// The task a `start_async_task` result started, the rule in launch_index.py.
export const taskIdIn = (body) => /task_id:\s*(\S+)/.exec(String(body ?? ''))?.[1] || null

// ---- what it acted on ---------------------------------------------------

// Tried in order when a tool has no argument of its own in the table.
const LIKELY_KEYS = [
  'query',
  'path',
  'file_path',
  'url',
  'command',
  'pattern',
  'name',
  'title',
  'text',
  'question',
  'description',
  'prompt',
  'user_prompt',
  'code',
  'questions',
]

function fromList(key, list) {
  if (key === 'todos') return plural(list.length, 'step')
  if (key === 'questions') {
    return list.length > 1 ? plural(list.length, 'question') : list[0].question
  }
  const [first, ...rest] = list
  if (typeof first !== 'string') return plural(list.length, 'item')
  return rest.length ? `${first} +${rest.length} more` : first
}

const present = (value) => (Array.isArray(value) ? value.length > 0 : !!String(value ?? '').trim())

const PATH_KEYS = ['path', 'file_path', 'script_path']
const PATH_PARTS = 3

// The end of a path is the part that says what it is, and a row has one line. The
// whole path is in IN.
function shortPath(path) {
  const parts = path.split(/[\\/]/).filter(Boolean)
  return parts.length > PATH_PARTS ? `…/${parts.slice(-PATH_PARTS).join('/')}` : path
}

function scopeOf(name, args) {
  if (!['tr_grep', 'tr_glob'].includes(name)) return ''
  const path = args.path || args.directory
  if (typeof path !== 'string' || ['', '/', '.'].includes(path.trim())) return ''
  return ` in ${shortPath(path)}`
}

export function toolTarget(name = '', args) {
  if (args == null) return ''
  if (typeof args !== 'object') return oneLine(args)
  const own = entry(name)?.[1]
  const key = [own, ...LIKELY_KEYS, 'reason'].find((k) => k && present(args[k]))
  if (key) {
    const value = args[key]
    if (Array.isArray(value)) return fromList(key, value)
    const text = oneLine(value)
    return (
      (PATH_KEYS.includes(key) ? shortPath(text) : text) + (key === own ? scopeOf(name, args) : '')
    )
  }
  const text = Object.values(args).find((v) => typeof v === 'string' && v.trim())
  return text ? oneLine(text) : ''
}

// ---- how it went --------------------------------------------------------

function parsed(body) {
  if (typeof body !== 'string' || !/^\s*[{[]/.test(body)) return null
  try {
    return JSON.parse(body)
  } catch {
    return null
  }
}

// A command that exits badly still comes back as a normal result, so the daemon's
// flag alone misses it. grep exits 1 to say it found nothing, which is an answer.
export function toolFailed(name, body, flagged = false) {
  if (flagged) return true
  const exit = parsed(body)?.result?.exit_code
  return Number(exit) > (name === 'tr_grep' ? 1 : 0)
}

const SAID = { write_todos: 'Updated', start_async_task: 'Started', cancel_async_task: 'Stopped' }

function shellOutcome(name, result) {
  const lines = String(result.stdout || '')
    .split('\n')
    .filter((line) => line.trim())
  if (name === 'tr_grep')
    return lines.length ? plural(lines.length, 'match', 'matches') : 'No matches'
  if (!lines.length) return 'Done'
  const more = lines.length > 1 ? ` +${lines.length - 1} lines` : ''
  return clip(oneLine(lines[0]), OUTCOME_CHARS - more.length) + more
}

function resultOutcome(name, result) {
  if ('exit_code' in result) return shellOutcome(name, result)
  if ('total_lines' in result) return plural(result.total_lines, 'line')
  if (Array.isArray(result.entries)) {
    const count = result.total ?? result.entries.length
    return name === 'tr_glob' ? plural(count, 'file') : plural(count, 'entry', 'entries')
  }
  if ('written_to' in result) return 'Saved'
  if ('deleted' in result) return 'Deleted'
  if (typeof result.response === 'string') return clip(oneLine(result.response), OUTCOME_CHARS)
  return 'Done'
}

const isResultBody = (value) => !!value && typeof value === 'object' && !Array.isArray(value)

export function toolOutcome(name = '', body, failed = false) {
  if (toolFailed(name, body, failed)) return 'Did not work'
  if (SAID[name]) return SAID[name]
  const data = parsed(body)
  if (isResultBody(data?.result)) return resultOutcome(name, data.result)
  if (data?.result_count != null) return plural(data.result_count, 'result')
  if (data?.offloaded) return `${Math.round(data.size_chars / 1000)}k characters`
  if (Array.isArray(data)) return plural(data.length, 'item')
  if (data) return 'Done'
  const first = String(body ?? '')
    .split('\n')
    .find((line) => line.trim())
  // The start of a JSON body too long to arrive whole.
  if (!first || /^\s*[{[]/.test(first)) return 'Done'
  return clip(oneLine(first), OUTCOME_CHARS)
}

// ---- behind the click ---------------------------------------------------

const pretty = (value) => (typeof value === 'string' ? value : JSON.stringify(value, null, 2))

// What the tool was given, without the `reason`, which has its own line.
export function toolInput(args) {
  if (args == null) return ''
  if (typeof args !== 'object') return String(args)
  const rest = Object.entries(args).filter(([key]) => key !== 'reason')
  if (rest.length === 1) return pretty(rest[0][1])
  return rest.map(([key, value]) => `${key}: ${pretty(value)}`).join('\n')
}

function shellOutput(result) {
  const parts = [result.stdout, result.stderr].filter((part) => String(part ?? '').trim())
  if (result.exit_code) parts.push(`Exit code ${result.exit_code}`)
  return parts.join('\n\n')
}

function entryLine(item) {
  if (typeof item === 'string') return item
  return `${item.name ?? item.path}${item.type === 'dir' ? '/' : ''}`
}

function resultOutput(result) {
  if (typeof result.content === 'string') return result.content
  if ('exit_code' in result) return shellOutput(result)
  if (Array.isArray(result.entries)) return result.entries.map(entryLine).join('\n')
  if (typeof result.response === 'string') return result.response
  return pretty(result)
}

function failureText(data) {
  const { error, message } = data
  return (typeof error === 'string' ? error : error?.message) || message || ''
}

const webResult = (r) => [r.title, r.url, r.snippet].filter(Boolean).join('\n')

// What came back, as it reads best: a file's text, a command's output, a list.
export function toolOutput(body) {
  const data = parsed(body)
  if (!data) return String(body ?? '')
  if (Array.isArray(data)) return pretty(data)
  if (data.error) return failureText(data) || pretty(data)
  if (isResultBody(data.result)) return resultOutput(data.result)
  if (Array.isArray(data.results)) return data.results.map(webResult).join('\n\n')
  if (data.offloaded) {
    const note = `${data.size_chars} characters in all. The agent can read the rest.`
    return [data.head, data.tail, note].filter(Boolean).join('\n…\n')
  }
  return pretty(data)
}
