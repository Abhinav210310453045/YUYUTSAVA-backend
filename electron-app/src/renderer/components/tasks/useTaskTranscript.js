import { useEffect, useState } from 'react'
import { getTaskLogs } from '../../api/client'
import { TODO_TOOL } from '../../conversations/steps'
import { isHousekeeping } from '../../conversations/toolView'

const POLL_MS = 1500

function argsOf(raw) {
  if (typeof raw !== 'string') return raw
  try {
    return JSON.parse(raw)
  } catch {
    return raw
  }
}

// A task's transcript as its steps, each tool shaped for the same block the chat
// draws. Once it has ended its answer is its last words, whole: the daemon's
// `summary` is cut short. Until then they are just the latest thing it said.
export function readTranscript(messages = [], live = false) {
  const steps = []
  let current = null
  messages.forEach((m, i) => {
    if (m.role === 'tool_call') {
      current = { key: i, name: m.tool_name, args: argsOf(m.tool_args), done: false }
      // One list, kept where it first appeared, as in a chat.
      const list = m.tool_name === TODO_TOOL && steps.find((s) => s.tool?.name === TODO_TOOL)
      if (list) list.tool.args = current.args
      else if (!isHousekeeping(m.tool_name)) steps.push({ tool: current })
    } else if (m.role === 'tool_result' && current) {
      current.done = true
      current.out = m.text
      current.failed = m.status === 'error'
    } else if (m.role === 'assistant' && m.text) {
      steps.push({ text: m.text })
    } else if (m.role === 'thinking') {
      steps.push({ thought: { text: m.text, tokens: m.tokens, exact: m.exact } })
    }
  })
  const last = messages[messages.length - 1]
  const answered = !live && last?.role === 'assistant' && last.text
  return answered ? { steps: steps.slice(0, -1), answer: last.text } : { steps, answer: '' }
}

// Follows a task's steps while it runs, and stops once it has finished.
export function useTaskTranscript(taskId, live) {
  const [transcript, setTranscript] = useState(null)

  // Not in the effect below, which runs again when the task ends and would blink.
  useEffect(() => setTranscript(null), [taskId])

  useEffect(() => {
    if (!taskId) return undefined
    let stale = false
    const pull = () =>
      getTaskLogs(taskId)
        .then((res) => !stale && setTranscript(readTranscript(res.messages, live)))
        .catch(() => !stale && setTranscript((t) => t || { steps: [], answer: '' }))
    pull()
    const timer = live ? setInterval(pull, POLL_MS) : null
    return () => {
      stale = true
      if (timer) clearInterval(timer)
    }
  }, [taskId, live])

  return transcript
}
