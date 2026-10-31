// How an ask is put into words, wherever it shows.
const SURFACE_LABEL = {
  chat: 'Your chat',
  voice: 'Voice',
  tinker: 'Tinker',
  background: 'A background task',
  cli: 'The terminal',
}

export const isQuestion = (ask) =>
  ['user_question', 'orchestrator_ask'].includes(ask?.interrupt_value?.type)

export const askerOf = (ask) => ask.agent_label || SURFACE_LABEL[ask.surface] || 'An agent'

export function askHeadline(ask) {
  const who = ask.agent_label || 'An agent'
  return isQuestion(ask) ? `${who} has a question` : `${who} needs your permission`
}

// A question's title comes from the agent's side; a permission reads as what it is.
export const askTitle = (ask) =>
  (isQuestion(ask) ? ask.title : 'Allow this?') || 'A question for you'

// Consent option metadata: plain labels + whether the option is affirmative.
// session/project are the Claude/Cursor-style "allow for this session / project"
// allowlist scopes — losing them would silently downgrade every permission grant
// to a one-shot.
const OPTIONS = {
  approve: { label: 'Allow once', affirmative: true },
  session: { label: 'Allow for this chat', affirmative: true },
  project: { label: 'Allow for this project', affirmative: true },
  reject: { label: 'Don’t allow', affirmative: false },
  yes: { label: 'Yes', affirmative: true },
  no: { label: 'No', affirmative: false },
}

export function optionWords(option) {
  const key = String(option).toLowerCase()
  return (
    OPTIONS[key] || {
      label: option,
      affirmative: /allow|approve|yes|session|project/.test(key),
    }
  )
}

// Defensive: the server formats bodies into readable text, but a raw JSON blob
// arriving from an older producer should still render as indented lines.
export function prettyBody(body) {
  if (body == null) return ''
  if (typeof body !== 'string') {
    try {
      return JSON.stringify(body, null, 2)
    } catch {
      return String(body)
    }
  }
  const trimmed = body.trim()
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    try {
      return JSON.stringify(JSON.parse(trimmed), null, 2)
    } catch {
      /* not JSON */
    }
  }
  return body
}

// The word a block uses for the same thing, so the popup and the chat agree.
const toolVerb = (operation) => {
  const word = String(operation || '').toUpperCase()
  return word === 'EXECUTE' ? 'RUN' : word
}

// One-line gist: the operation and its target, not the whole multi-line body.
export function askSummary(ask) {
  const iv = ask.interrupt_value || {}
  if (iv.type === 'task_runner_permission') {
    const paths = Array.isArray(iv.paths) ? iv.paths : iv.paths ? [iv.paths] : []
    const op = toolVerb(iv.operation)
    const first = paths[0] || ''
    const more = paths.length > 1 ? ` +${paths.length - 1} more` : ''
    return `${op} ${first}${more}`.trim()
  }
  if (iv.type === 'permission_request') return iv.command || iv.reason || ''
  if (isQuestion(ask)) return iv.question || ask.body || ''
  return (ask.body || '').split('\n')[0]
}
