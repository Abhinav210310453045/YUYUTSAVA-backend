// What the agent did, in words anyone can read. The tool's real name stays one
// click away in the activity list.
//
// [what it did, what it is doing]
const EXACT = {
  tool_search: ['Found the right tools', 'Finding the right tools'],
  start_async_task: ['Started a background task', 'Starting a background task'],
  check_async_task: ['Checked on a background task', 'Checking on a background task'],
  update_async_task: ['Updated a background task', 'Updating a background task'],
  cancel_async_task: ['Stopped a background task', 'Stopping a background task'],
  list_async_tasks: ['Checked background tasks', 'Checking background tasks'],
  task: ['Asked a helper', 'Asking a helper'],
  write_todos: ['Made a plan', 'Making a plan'],
  read_file: ['Read a file', 'Reading a file'],
  write_file: ['Saved a file', 'Saving a file'],
  edit_file: ['Edited a file', 'Editing a file'],
  ls: ['Looked through a folder', 'Looking through a folder'],
  glob: ['Searched for files', 'Searching for files'],
  grep: ['Searched inside files', 'Searching inside files'],
  tr_ls: ['Looked through a folder', 'Looking through a folder'],
  tr_grep: ['Searched inside files', 'Searching inside files'],
  tr_fetch_url: ['Read a web page', 'Reading a web page'],
  tr_run_python: ['Ran some code', 'Running some code'],
  tr_execute: ['Ran a command', 'Running a command'],
}

const PREFIXES = [
  ['ws_', 'Searched the web', 'Searching the web'],
  ['tr_read', 'Read a file', 'Reading a file'],
  ['tr_write', 'Saved a file', 'Saving a file'],
  ['tr_edit', 'Edited a file', 'Editing a file'],
  ['tr_', 'Worked on your computer', 'Working on your computer'],
  ['mem_', 'Checked its memory', 'Checking its memory'],
  ['um_', 'Noted something to remember', 'Noting something to remember'],
  ['ctx_', 'Looked back through this chat', 'Looking back through this chat'],
  ['sk_', 'Used a skill', 'Using a skill'],
  ['vis_', 'Made a visual', 'Making a visual'],
  ['artifact_', 'Made an artifact', 'Making an artifact'],
  ['todo_', 'Updated your TODOs', 'Updating your TODOs'],
  ['db_', 'Looked at the database', 'Looking at the database'],
]

// The agent finding its own tools is its own business, so a list of what it did
// for you leaves this out.
export const isHousekeeping = (name) => name === 'tool_search'

export function toolLabel(name = '') {
  const exact = EXACT[name]
  if (exact) return { done: exact[0], live: exact[1] }
  const prefixed = PREFIXES.find(([prefix]) => name.startsWith(prefix))
  if (prefixed) return { done: prefixed[1], live: prefixed[2] }
  const words = name.replace(/[_-]+/g, ' ').trim()
  return { done: `Used ${words}`, live: `Using ${words}` }
}

const lowerFirst = (text) => text.charAt(0).toLowerCase() + text.slice(1)

// `Searched the web and read a file ×2`. Three kinds of step at most, then a count.
export function summarize(labels) {
  const counts = new Map()
  for (const label of labels) counts.set(label, (counts.get(label) || 0) + 1)
  const parts = [...counts].map(([label, n]) => (n > 1 ? `${label} ×${n}` : label))
  if (parts.length === 0) return ''
  const shown = parts.slice(0, 3).map((part, i) => (i ? lowerFirst(part) : part))
  const rest = parts.length - shown.length
  if (rest > 0) return `${shown.join(', ')} and ${rest} more`
  if (shown.length === 1) return shown[0]
  return `${shown.slice(0, -1).join(', ')} and ${shown[shown.length - 1]}`
}
