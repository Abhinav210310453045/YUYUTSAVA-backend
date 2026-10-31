import React from 'react'
import { taskIdIn } from '../../conversations/toolView'
import { isLive, taskGroup, taskStatusWord } from '../../hooks/backgroundTasks'
import { useSSE } from '../../hooks/useSSE.jsx'
import ToolBlock from '../chat/ToolBlock'
import TaskActivity from './TaskActivity'

const STATE = { needs: 'running', running: 'running', done: 'done', failed: 'failed' }

// The chat's block for a task it started. The tool itself returns at once, so the
// block follows the task: how it stands on the line, and everything it has said
// and done when opened.
export default function BackgroundBlock({ tool, live, onOpenTasks }) {
  const { bgTasks } = useSSE()
  const taskId = taskIdIn(tool.out)
  const task = taskId ? bgTasks.get(taskId) : null
  const status = task && { state: STATE[taskGroup(task.status)], word: taskStatusWord(task) }
  return (
    <ToolBlock tool={tool} live={live} onOpenTasks={onOpenTasks} status={status}>
      {taskId && (
        <TaskActivity
          taskId={taskId}
          live={!!task && isLive(task)}
          summary={task?.summary}
          showAnswer={task?.status !== 'cancelled' && taskGroup(task?.status) !== 'failed'}
        />
      )}
    </ToolBlock>
  )
}
