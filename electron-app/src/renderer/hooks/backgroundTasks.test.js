import { describe, expect, it } from 'vitest'
import {
  applyTaskEvent,
  chipLabel,
  duration,
  isLive,
  taskGroup,
  taskLine,
  taskStatusWord,
  taskTitle,
  whenLabel,
} from './backgroundTasks'

const started = (extra = {}) => ({ task_id: 't', agent_name: 'a', ts: 100, ...extra })
const begin = () =>
  applyTaskEvent(undefined, 'async_task_started', started({ instruction_preview: 'Do it' }), {
    session_id: 'T-chat',
  })

describe('taskStatusWord', () => {
  it('says how a task stands', () => {
    expect(taskStatusWord({ status: 'running' })).toBe('Running')
    expect(taskStatusWord({ status: 'awaiting_user' })).toBe('Needs your answer')
    expect(taskStatusWord({ status: 'success' })).toBe('Finished')
    expect(taskStatusWord({ status: 'cancelled' })).toBe('Stopped')
    expect(taskStatusWord({ status: 'timeout' })).toBe('Could not finish')
  })

  it('says when a task is only waiting for its model', () => {
    const task = { status: 'running', waiting: 'Gemini 4 Hydrogen is busy' }
    expect(taskStatusWord(task)).toBe('Waiting for the model')
  })
})

describe('a task whose model does not answer', () => {
  const said = (kind_hint, text) => started({ kind_hint, text, ts: 120 })

  it('waits until it gets on', () => {
    const why = 'Gemini 4 Hydrogen is busy'
    const waiting = applyTaskEvent(begin(), 'async_task_progress', said('waiting', why))
    expect(waiting).toMatchObject({ status: 'running', waiting: why })
    expect(taskLine('async_task_progress', said('waiting', why))).toBe(
      `Task is waiting for the model: ${why}`,
    )
    const on = applyTaskEvent(waiting, 'async_task_progress', said('text', 'Reading it'))
    expect(on.waiting).toBe('')
  })

  it('can be carried on after it stopped', () => {
    const stopped = applyTaskEvent(
      begin(),
      'async_task_completed',
      started({ ok: false, summary: 'Busy.', model_failed: true, ts: 200 }),
    )
    expect(stopped).toMatchObject({ status: 'error', model_failed: true, summary: 'Busy.' })
    const again = applyTaskEvent(stopped, 'async_task_started', started({ ts: 300 }))
    expect(again).toMatchObject({
      status: 'running',
      model_failed: false,
      summary: null,
      completed_at: null,
      started_at: 300,
    })
  })
})

describe('applyTaskEvent', () => {
  it('knows a new task and the chat that started it', () => {
    expect(begin()).toMatchObject({
      status: 'running',
      instruction: 'Do it',
      parent_thread_id: 'T-chat',
      started_at: 100,
    })
  })

  it('keeps the start time as events arrive', () => {
    const next = applyTaskEvent(begin(), 'async_task_progress', { task_id: 't', ts: 160 })
    expect(next.started_at).toBe(100)
    expect(next.last_update_at).toBe(160)
  })

  it('clears a question once work resumes', () => {
    const waiting = applyTaskEvent(begin(), 'async_task_awaiting_user', {
      task_id: 't',
      ask_id: 'q',
    })
    expect(waiting).toMatchObject({ status: 'awaiting_user', pending_ask_id: 'q' })
    const resumed = applyTaskEvent(waiting, 'async_task_progress', { task_id: 't' })
    expect(resumed).toMatchObject({ status: 'running', pending_ask_id: null })
  })

  it('tells the ways a task can end apart', () => {
    const end = (data) => applyTaskEvent(begin(), 'async_task_completed', { task_id: 't', ...data })
    expect(end({ ok: true }).status).toBe('success')
    expect(end({ ok: false, summary: 'cancelled' }).status).toBe('cancelled')
    expect(end({ ok: false, summary: 'timeout after 3600s' }).status).toBe('timeout')
    expect(end({ ok: false, summary: 'it broke' }).status).toBe('error')
  })

  it('does not lose the chat when a later event carries none', () => {
    const next = applyTaskEvent(begin(), 'async_task_progress', { task_id: 't' }, {})
    expect(next.parent_thread_id).toBe('T-chat')
  })
})

describe('task groups', () => {
  it('sorts every status the daemon can send', () => {
    expect(taskGroup('awaiting_user')).toBe('needs')
    expect(taskGroup('queued')).toBe('running')
    expect(taskGroup('success')).toBe('done')
    expect(taskGroup('cancelled')).toBe('done')
    expect(taskGroup('timeout')).toBe('failed')
    expect(taskGroup('something new')).toBe('running')
  })

  it('knows what is still going', () => {
    expect(isLive({ status: 'running' })).toBe(true)
    expect(isLive({ status: 'awaiting_user' })).toBe(true)
    expect(isLive({ status: 'error' })).toBe(false)
  })
})

describe('wording', () => {
  it('names a task by what it was asked', () => {
    expect(taskTitle({ instruction: 'Check prices\nthoroughly' })).toBe('Check prices')
    expect(taskTitle({ instruction: '', agent_name: 'general-purpose' })).toBe('General purpose')
    expect(taskTitle({})).toBe('Background task')
  })

  it('never shows a generated id as a name', () => {
    expect(taskTitle({ agent_name: 'acb0249d-fd2e-5cd7-a290-42a2d9f44a8c' })).toBe(
      'Background task',
    )
  })

  it('says how long a task ran, or when it stopped', () => {
    expect(whenLabel({ status: 'running', started_at: 100 }, 234)).toBe('2m 14s')
    expect(whenLabel({ status: 'awaiting_user' }, 234)).toBe('Waiting for you')
    expect(whenLabel({ status: 'success', completed_at: 100 }, 130)).toBe('Finished just now')
    expect(whenLabel({ status: 'success', completed_at: 100 }, 400)).toBe('Finished 5 min ago')
    expect(whenLabel({ status: 'cancelled', completed_at: 100 }, 7300)).toBe('Stopped 2 hours ago')
    expect(whenLabel({ status: 'error', completed_at: 100 }, 86500)).toBe('Stopped 1 day ago')
  })

  it('reports to the activity panel with no ids', () => {
    const agent_name = 'acb0249d-fd2e-5cd7-a290-42a2d9f44a8c'
    const task_id = '01a1916c-b91f'
    const line = (kind, data) => taskLine(kind, { agent_name, task_id, ...data })
    expect(
      line('async_task_progress', { kind_hint: 'tool_call', text: 'tr_execute sleep 6' }),
    ).toBe('Task: RUN sleep 6')
    expect(line('async_task_progress', { kind_hint: 'text', text: 'Reading it' })).toBe(
      'Task: Reading it',
    )
    expect(line('async_task_started', { instruction_preview: 'Check prices' })).toBe(
      'Task started: Check prices',
    )
    expect(line('async_task_completed', { ok: true })).toBe('Task finished')
    expect(line('async_task_completed', { ok: false, summary: 'no network' })).toBe(
      'Task could not finish: no network',
    )
  })

  it('reads a duration', () => {
    expect(duration(9)).toBe('9s')
    expect(duration(134)).toBe('2m 14s')
    expect(duration(7300)).toBe('2h 1m')
    expect(duration(-5)).toBe('0s')
  })

  it('puts what needs attention first on the chip', () => {
    const r = { status: 'running' }
    const n = { status: 'awaiting_user' }
    const d = { status: 'success' }
    expect(chipLabel([r])).toBe('1 task running')
    expect(chipLabel([r, r])).toBe('2 tasks running')
    expect(chipLabel([r, n])).toBe('1 task needs you')
    expect(chipLabel([n, n])).toBe('2 tasks need you')
    expect(chipLabel([d, d])).toBe('2 tasks finished')
    expect(chipLabel([d, { status: 'error' }])).toBe('1 task could not finish')
  })
})
