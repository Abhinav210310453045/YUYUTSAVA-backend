import { toolWord } from '../conversations/toolView'
import { ago } from '../lib/time'

// A background task as the app holds it, built the same way from the daemon's
// list and from its stream, so a reconnect can't leave two versions. The daemon
// and the stream name statuses differently; the app has these groups.
const GROUPS = {
  awaiting_user: 'needs',
  queued: 'running',
  pending: 'running',
  running: 'running',
  interrupted: 'running',
  success: 'done',
  cancelled: 'done',
  error: 'failed',
  timeout: 'failed',
}

export const taskGroup = (status) => GROUPS[status] || 'running'
export const isLive = (task) => ['needs', 'running'].includes(taskGroup(task.status))

const STATUS_WORDS = {
  needs: 'Needs your answer',
  running: 'Running',
  done: 'Finished',
  failed: 'Could not finish',
}

export function taskStatusWord(task) {
  if (task.status === 'cancelled') return 'Stopped'
  if (task.waiting) return 'Waiting for the model'
  return STATUS_WORDS[taskGroup(task.status)]
}

export const TASK_GROUPS = [
  ['needs', 'Needs you'],
  ['running', 'Running'],
  ['done', 'Finished'],
  ['failed', 'Could not finish'],
]

function finishedStatus(data) {
  if (data.ok) return 'success'
  if (data.summary === 'cancelled') return 'cancelled'
  return String(data.summary || '').startsWith('timeout') ? 'timeout' : 'error'
}

// `event` is the stream's envelope: its `session_id` is the chat that started the
// task, and `data` the event itself.
export function applyTaskEvent(prev, kind, data, event = {}) {
  const ts = data.ts || Date.now() / 1000
  const task = { task_id: data.task_id, status: 'running', instruction: '', ...prev }
  const next = {
    ...task,
    agent_name: data.agent_name || task.agent_name,
    parent_thread_id: event.session_id || task.parent_thread_id,
    started_at: task.started_at || ts,
    last_update_at: ts,
    waiting: data.kind_hint === 'waiting' ? data.text : '',
  }
  if (kind === 'async_task_started') {
    // A task that stopped can be carried on, so this also clears how it ended.
    Object.assign(next, { status: 'running', completed_at: null, error: null, summary: null })
    next.model_failed = false
    if (task.completed_at) next.started_at = ts
    next.instruction = data.instruction_preview || task.instruction
  } else if (kind === 'async_task_awaiting_user') {
    next.status = 'awaiting_user'
    next.pending_ask_id = data.ask_id
  } else if (kind === 'async_task_completed') {
    next.status = finishedStatus(data)
    next.summary = data.summary
    next.completed_at = ts
    next.pending_ask_id = null
    next.model_failed = !!data.model_failed
  } else if (kind === 'async_task_progress' && task.status === 'awaiting_user') {
    // The daemon reports a resume as progress: the question has been answered.
    next.status = 'running'
    next.pending_ask_id = null
  }
  return next
}

// The host can name an agent by a generated id, which is no name to show anyone.
const GENERATED_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-/i

export function taskTitle(task) {
  const line = (task.instruction || '').split('\n')[0].trim()
  if (line) return line
  const agent = task.agent_name
  if (!agent || GENERATED_ID.test(agent)) return 'Background task'
  const name = agent.replace(/[-_]+/g, ' ')
  return name.charAt(0).toUpperCase() + name.slice(1)
}

export function duration(seconds) {
  const s = Math.max(0, Math.floor(seconds))
  if (s < 60) return `${s}s`
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

// A row's line under its title: how long it has run, or when it stopped.
export function whenLabel(task, now) {
  const group = taskGroup(task.status)
  if (group === 'running') return task.started_at ? duration(now - task.started_at) : ''
  if (group === 'needs') return 'Waiting for you'
  const ended = ago(now - (task.completed_at || task.last_update_at || now))
  return group === 'failed' || task.status === 'cancelled'
    ? `Stopped ${ended}`
    : `Finished ${ended}`
}

// One line of the activity panel. The popup holds the detail.
export function taskLine(kind, data) {
  const title = taskTitle({ instruction: data.instruction_preview || data.title, ...data })
  if (kind === 'async_task_started') return `Task started: ${title}`
  if (kind === 'async_task_awaiting_user') return `Task needs your answer: ${title}`
  if (kind === 'async_task_completed') {
    return data.ok ? 'Task finished' : `Task could not finish: ${data.summary || title}`
  }
  if (!data.text) return 'Task is working'
  if (data.kind_hint === 'waiting') return `Task is waiting for the model: ${data.text}`
  if (data.kind_hint !== 'tool_call') return `Task: ${data.text}`
  const [name, ...rest] = data.text.split(' ')
  return `Task: ${[toolWord(name), ...rest].join(' ')}`
}

// What the chip in a chat's box says about that chat's tasks.
export function chipLabel(tasks) {
  const needs = tasks.filter((t) => taskGroup(t.status) === 'needs').length
  const running = tasks.filter((t) => taskGroup(t.status) === 'running').length
  if (needs) return `${plural(needs, 'task')} ${needs === 1 ? 'needs' : 'need'} you`
  if (running) return `${plural(running, 'task')} running`
  const failed = tasks.filter((t) => taskGroup(t.status) === 'failed').length
  if (failed) return `${plural(failed, 'task')} could not finish`
  return `${plural(tasks.length, 'task')} finished`
}
