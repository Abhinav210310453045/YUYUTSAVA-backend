import { toolLabel } from './toolLabels'

// The chat reads as one reply per turn, however many messages the store holds:
// each tool call closes a message, so one answer can be several in a row. This
// folds them for display only. The list itself stays flat, because the voice
// view, replay and feedback all address single messages.

function stepsOf(rows) {
  const steps = []
  for (const { message } of rows) {
    for (const event of message.events || []) {
      if (event.kind === 'tool_call') {
        steps.push({ ...toolLabel(event.name), name: event.name, args: event.args })
      } else if (event.kind === 'tool_result') {
        const call = steps.findLast((s) => s.name === event.name && s.result === undefined)
        if (call) call.result = event.preview || ''
      } else if (event.kind === 'subagent_text') {
        steps.push({ done: 'A helper wrote', live: 'A helper is writing', text: event.text })
      } else if (event.text) {
        steps.push({ done: event.text, live: event.text })
      }
    }
  }
  return steps
}

const hasContent = ({ message: m }) =>
  !!(m.text || m.images?.length || m.artifacts?.length || m.audioChunks?.length || m.audioUrl)

function finishTurn(turn) {
  const steps = stepsOf(turn.rows)
  const shown = turn.rows.filter(hasContent)
  const last = [...shown].reverse().find(({ message }) => message.text)
  return {
    ...turn,
    steps,
    rows: shown,
    // What Copy and the reactions act on: the whole answer, under the id of the
    // message that ended it.
    reply: last && {
      ...last.message,
      text: shown
        .map(({ message }) => message.text)
        .filter(Boolean)
        .join('\n\n'),
    },
    hasStreaming: turn.rows.some(({ message }) => message.streaming),
  }
}

export function groupTurns(messages) {
  const items = []
  let turn = null
  messages.forEach((message, index) => {
    if (message.role !== 'assistant' || message.error || message.clarify) {
      turn = null
      items.push({ kind: 'row', key: message.id, message, index })
      return
    }
    if (!turn) {
      turn = { kind: 'turn', key: message.id, first: index, rows: [] }
      items.push(turn)
    }
    turn.rows.push({ message, index })
  })
  return items.map((item) => (item.kind === 'turn' ? finishTurn(item) : item))
}
