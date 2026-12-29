import React, { useState } from 'react'
import { cancelBackgroundTask, respondAsk } from '../../api/client'
import { duration, isLive, taskGroup, taskStatusWord, taskTitle } from '../../hooks/backgroundTasks'
import AskCard from '../asks/AskCard'
import { Alert, Tile } from '../ui'
import ContinueTask from './ContinueTask'
import TaskActivity from './TaskActivity'

// A chat is titled by its first message, which can run to a whole sentence.
const shortTitle = (title) => (title.length > 40 ? `${title.slice(0, 38).trimEnd()}…` : title)

export default function TaskDetail({ task, chatTitle, ask, onOpenChat, onRetry, now }) {
  const live = isLive(task)
  const group = taskGroup(task.status)
  const [problem, setProblem] = useState('')
  const ended = task.completed_at || now
  const meta = [
    taskStatusWord(task),
    group !== 'needs' && task.started_at && duration(ended - task.started_at),
    chatTitle && `from ${shortTitle(chatTitle)}`,
  ]

  const cancel = () =>
    cancelBackgroundTask(task.task_id).catch(() => setProblem('It could not be stopped.'))

  return (
    <>
      <h3 title={taskTitle(task)}>{taskTitle(task)}</h3>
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
        {group === 'failed' && !task.model_failed && task.instruction && (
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
      {task.waiting && (
        <p className="tasks__meta">{task.waiting}. It keeps trying for up to 10 minutes.</p>
      )}
      {task.model_failed && <ContinueTask task={task} />}
      {group === 'failed' && !task.model_failed && (
        <div className="tasks__block">
          <Alert title="This task could not finish.">{task.error || task.summary}</Alert>
        </div>
      )}
      <TaskActivity
        taskId={task.task_id}
        live={live}
        stalled={!!task.waiting || task.model_failed}
        summary={task.summary}
        showAnswer={group === 'done' && task.status !== 'cancelled'}
      />
    </>
  )
}
