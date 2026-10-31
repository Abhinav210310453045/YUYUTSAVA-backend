import { useEffect, useState } from 'react'
import { getTaskLogs } from '../../api/client'
import { isHousekeeping, toolLabel } from '../../conversations/toolLabels'

const POLL_MS = 1500

function pretty(raw) {
  if (raw == null || raw === '') return ''
  try {
    return JSON.stringify(typeof raw === 'string' ? JSON.parse(raw) : raw, null, 2)
  } catch {
    return String(raw)
  }
}

// A task's transcript as steps in plain words, each with its raw detail behind it.
// Its answer is its last words, whole: the daemon's `summary` is cut short.
export function readTranscript(messages = []) {
  const steps = []
  let current = null
  for (const m of messages) {
    if (m.role === 'tool_call') {
      current = { label: toolLabel(m.tool_name).done, detail: pretty(m.tool_args) }
      if (!isHousekeeping(m.tool_name)) steps.push(current)
    } else if (m.role === 'tool_result' && current) {
      current.detail = [current.detail, m.text].filter(Boolean).join('\n\n')
      current.failed = m.status === 'error'
    } else if (m.role === 'assistant' && m.text) {
      steps.push({ label: 'Wrote', detail: m.text })
    }
  }
  const last = messages[messages.length - 1]
  const answered = last?.role === 'assistant' && last.text
  return answered ? { steps: steps.slice(0, -1), answer: last.text } : { steps, answer: '' }
}

// Follows a task's steps while it runs, and stops once it has finished.
export function useTaskTranscript(taskId, live) {
  const [transcript, setTranscript] = useState(null)

  useEffect(() => {
    if (!taskId) return undefined
    let stale = false
    setTranscript(null)
    const pull = () =>
      getTaskLogs(taskId)
        .then((res) => !stale && setTranscript(readTranscript(res.messages)))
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
