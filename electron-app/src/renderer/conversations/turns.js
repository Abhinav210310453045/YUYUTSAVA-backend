import { TODO_TOOL } from './steps'
import { isHousekeeping } from './toolView'

// The chat reads as one reply per turn, however many messages the store holds:
// each tool call closes a message, so one answer can be several in a row. This
// folds them for display only. The list itself stays flat, because the voice
// view, replay and feedback all address single messages.

const hasContent = ({ message: m }) =>
  !!(m.text || m.images?.length || m.artifacts?.length || m.audioChunks?.length || m.audioUrl)

// How many tools of an unbroken run stay on show. The rest are one click away.
const SHOWN_IN_A_RUN = 5

// The steps stay on show: they are the map of the work, however long it runs.
export function foldRun(tools) {
  const steps = tools.filter((tool) => tool.name === TODO_TOOL)
  const rest = tools.filter((tool) => tool.name !== TODO_TOOL)
  return {
    earlier: rest.slice(0, -SHOWN_IN_A_RUN),
    recent: [...steps, ...rest.slice(-SHOWN_IN_A_RUN)],
  }
}

function runAtEnd(blocks, key) {
  const last = blocks[blocks.length - 1]
  if (last?.kind === 'run') return last
  const run = { kind: 'run', key, tools: [] }
  blocks.push(run)
  return run
}

// A result belongs to the call with its id. A daemon too old to send ids leaves
// only the name, so it goes to the newest call of that tool still open.
const callOf = (tools, event) =>
  (event.id && tools.find((t) => t.id === event.id)) ||
  tools.findLast((t) => t.name === event.name && !t.done)

function applyEvent(event, key, tools, blocks) {
  if (event.kind === 'tool_call') {
    const tool = { key: event.id || key, id: event.id, name: event.name, args: event.args }
    tool.done = false
    // The agent rewrites its whole list each time. One turn has one list, kept where
    // it first appeared and updated there.
    const list = event.name === TODO_TOOL && tools.find((t) => t.name === TODO_TOOL)
    if (list) list.args = event.args
    tools.push(tool)
    if (!isHousekeeping(event.name) && !list) runAtEnd(blocks, tool.key).tools.push(tool)
  } else if (event.kind === 'tool_result') {
    const call = callOf(tools, event)
    if (!call) return
    call.done = true
    call.out = event.full ?? event.preview ?? ''
    call.failed = !!event.error
  } else if (event.kind === 'subagent_text') {
    const helper = tools.findLast((t) => t.name === 'task' && !t.done)
    if (helper) helper.words = (helper.words || '') + event.text
    else blocks.push({ kind: 'note', key, text: event.text })
  } else if (event.text) {
    blocks.push({ kind: 'note', key, text: event.text })
  }
}

// Words and tools in the order they happened. A message's thinking came first,
// though its summary arrives once the words have.
function blocksOf(rows) {
  const blocks = []
  const tools = []
  for (const row of rows) {
    const { id, text } = row.message
    const events = row.message.events || []
    events.forEach((event, i) => {
      if (event.kind !== 'thinking') return
      const open = !!event.open && !text
      blocks.push({ kind: 'thinking', key: `${id}-${i}`, thought: event, open })
    })
    if (hasContent(row)) blocks.push({ kind: 'text', key: id, message: row.message })
    events.forEach((event, i) => {
      if (event.kind !== 'thinking') applyEvent(event, `${id}-${i}`, tools, blocks)
    })
  }
  return blocks
}

function finishTurn(turn) {
  const shown = turn.rows.filter(hasContent)
  const last = [...shown].reverse().find(({ message }) => message.text)
  return {
    ...turn,
    blocks: blocksOf(turn.rows),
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

// Whether the turn is between steps, with nothing else on screen moving.
export function isBetweenSteps(turn) {
  const last = turn.blocks[turn.blocks.length - 1]
  if (last?.kind === 'text') return !last.message.streaming
  if (last?.kind === 'run') return last.tools.every((t) => t.done)
  // The line says it is thinking, so nothing else need say the turn is alive.
  if (last?.kind === 'thinking') return !last.open
  return true
}

// The voice screen keeps its bubbles and shows the tools between them, in order.
export function voiceRows(messages) {
  return groupTurns(messages).flatMap((item) => {
    if (item.kind === 'row') return [item]
    return item.blocks
      .filter((block) => block.kind !== 'note' && block.kind !== 'thinking')
      .map((block) =>
        block.kind === 'run'
          ? { key: block.key, tools: block.tools }
          : { key: block.key, message: block.message, index: messages.indexOf(block.message) },
      )
  })
}
