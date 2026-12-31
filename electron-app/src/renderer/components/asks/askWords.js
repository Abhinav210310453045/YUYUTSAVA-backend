import { readable } from '../../conversations/readable'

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
  (isQuestion(ask) ? ask.title : `${ask.interrupt_value?.title || 'Allow this'}?`) ||
  'A question for you'

// The server formats bodies into readable text; an older producer's raw blob
// still shouldn't reach the screen as one.
export const prettyBody = (body) => readable(body)

// Consent option metadata: plain labels + whether the option is affirmative.
// session/project are the Claude/Cursor-style "allow for this session / project"
// allowlist scopes — losing them would silently downgrade every permission grant
// to a one-shot.
const OPTIONS = {
  approve: { label: 'Allow once', affirmative: true },
  session: { label: 'Allow in this chat', affirmative: true },
  project: { label: 'Always in this project', affirmative: true },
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

// One line about it, where there is no room for the card.
export function askSummary(ask) {
  const iv = ask.interrupt_value || {}
  if (iv.type === 'permission') return (iv.lines?.[0]?.text || '').split('\n')[0]
  if (isQuestion(ask)) return iv.question || ask.body || ''
  return (ask.body || '').split('\n')[0]
}
