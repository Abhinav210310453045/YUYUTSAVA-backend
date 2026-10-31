import React, { useState } from 'react'
import { CaretRight } from '@phosphor-icons/react'
import { cancelBackgroundTask, respondAsk } from '../../api/client'
import { duration, isLive, taskGroup, taskTitle } from '../../hooks/backgroundTasks'
import AskCard from '../asks/AskCard'
import { Alert, Tile } from '../ui'
import { useTaskTranscript } from './useTaskTranscript'

const STATUS = {
  needs: 'Needs your answer',
  running: 'Running',
  done: 'Finished',
  failed: 'Could not finish',
}

// A chat is titled by its first message, which can run to a whole sentence.
const shortTitle = (title) => (title.length > 40 ? `${title.slice(0, 38).trimEnd()}…` : title)

function Step({ step, last }) {
  const [open, setOpen] = useState(last)
  return (
    <div className="tasks__step" data-open={open}>
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <CaretRight aria-hidden />
        {step.label}
        {step.failed && <em>Did not work</em>}
      </button>
      {open && step.detail && <div className="tasks__step-body">{step.detail}</div>}
    </div>
  )
}

export default function TaskDetail({ task, chatTitle, ask, onOpenChat, onRetry, now }) {
  const live = isLive(task)
  const group = taskGroup(task.status)
  const transcript = useTaskTranscript(task.task_id, live)
  const steps = transcript?.steps
  const answer = transcript?.answer || task.summary
  const [problem, setProblem] = useState('')
  const ended = task.completed_at || now
  const meta = [
    task.status === 'cancelled' ? 'Stopped' : STATUS[group],
    group !== 'needs' && task.started_at && duration(ended - task.started_at),
    chatTitle && `from ${shortTitle(chatTitle)}`,
  ]

  const cancel = () =>
    cancelBackgroundTask(task.task_id).catch(() => setProblem('It could not be stopped.'))

  return (
    <>
      <h3>{taskTitle(task)}</h3>
      <p className="tasks__meta">{meta.filter(Boolean).join(', ')}</p>
      <div className="tasks__actions">
        {task.parent_thread_id && (
          <Tile size="s" onClick={() => onOpenChat(task.parent_thread_id)}>
            Open chat
          </Tile>
        )}
        {live && (
          <Tile size="s" onClick={cancel}>
            Cancel
          </Tile>
        )}
        {group === 'failed' && task.instruction && (
          <Tile size="s" variant="primary" onClick={() => onRetry(task)}>
            Try again
          </Tile>
        )}
      </div>
      {ask && (
        <div className="tasks__block">
          <AskCard ask={ask} onAnswer={(_ask, response) => respondAsk(ask.ask_id, response)} />
        </div>
      )}
      {problem && (
        <div className="tasks__block">
          <Alert title={problem}>Try again in a moment.</Alert>
        </div>
      )}
      {group === 'failed' && (
        <div className="tasks__block">
          <Alert title="This task could not finish.">{task.error || task.summary}</Alert>
        </div>
      )}
      {group === 'done' && answer && task.status !== 'cancelled' && (
        <div className="tasks__result">{answer}</div>
      )}
      {!transcript && <p className="tasks__empty">Loading its steps</p>}
      {steps?.map((step, i) => (
        <Step key={i} step={step} last={live && i === steps.length - 1} />
      ))}
    </>
  )
}
